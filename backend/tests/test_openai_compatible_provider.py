"""OpenAI-compatible (self-hosted/local) provider and its place in the chain."""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Config, _env  # noqa: E402
from services import llm_service  # noqa: E402
from services.providers.factory import ProviderFactory  # noqa: E402
from services.providers.openai_compatible_provider import OpenAICompatibleProvider  # noqa: E402

MODULE = "services.providers.openai_compatible_provider"


@pytest.fixture(autouse=True)
def _reset_factory():
    ProviderFactory.reset_cache()
    yield
    ProviderFactory.reset_cache()


def _config(monkeypatch, **values):
    defaults = {
        "GROQ_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
        "OPENAI_COMPATIBLE_BASE_URL": "",
        "OPENAI_COMPATIBLE_MODEL": "",
        "OPENAI_COMPATIBLE_API_KEY": "",
    }
    defaults.update(values)
    for name, value in defaults.items():
        monkeypatch.setattr(Config, name, value)


class _Resp:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, lines=None):
        self.status_code = status_code
        self._json = json_data if json_data is not None else {}
        self.text = text
        self.headers = headers or {}
        self._lines = lines or []

    def json(self):
        return self._json

    def iter_lines(self):
        return iter(self._lines)


def _ok(content='{"title": "ok"}'):
    return _Resp(200, {"choices": [{"message": {"content": content}}],
                       "usage": {"prompt_tokens": 11, "completion_tokens": 22}})


def _capture(monkeypatch, *responses):
    """Fake requests.post: records calls and replays `responses` (last repeats)."""
    sent = []
    queue = list(responses)

    def fake_post(url, json=None, headers=None, timeout=None, stream=False, **_):
        sent.append({"url": url, "json": json, "headers": headers, "timeout": timeout, "stream": stream})
        return queue.pop(0) if len(queue) > 1 else queue[0]

    monkeypatch.setattr(f"{MODULE}.requests.post", fake_post)
    return sent


# --- provider: call -------------------------------------------------------

def test_call_posts_openai_shape_and_parses_json(monkeypatch):
    sent = _capture(monkeypatch, _ok())
    provider = OpenAICompatibleProvider("http://localhost:11434/v1/", model="llama3.1")
    result = provider.call("system", "user logs", max_tokens=999)

    assert result["content"] == {"title": "ok"}
    assert result["error"] is None
    assert result["provider"] == "openai-compatible"
    assert (result["tokens_input"], result["tokens_output"]) == (11, 22)
    assert sent[0]["url"] == "http://localhost:11434/v1/chat/completions"
    assert sent[0]["json"]["model"] == "llama3.1"
    assert sent[0]["json"]["messages"] == [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "user logs"},
    ]
    assert sent[0]["json"]["max_tokens"] == 999
    assert sent[0]["json"]["response_format"] == {"type": "json_object"}
    # No key configured: no Authorization header is sent at all.
    assert "Authorization" not in sent[0]["headers"]


def test_call_sends_authorization_only_when_a_key_is_configured(monkeypatch):
    sent = _capture(monkeypatch, _ok())
    OpenAICompatibleProvider("http://host/v1", model="m", api_key="secret").call("s", "u")
    assert sent[0]["headers"]["Authorization"] == "Bearer secret"


def test_full_chat_completions_url_is_accepted_as_base_url():
    provider = OpenAICompatibleProvider("http://host/v1/chat/completions", model="m")
    assert provider.chat_url == "http://host/v1/chat/completions"
    assert provider.models_url == "http://host/v1/models"


def test_call_retries_without_response_format_when_the_server_rejects_it(monkeypatch):
    rejected = _Resp(400, {"error": {"message": "unknown field response_format"}}, text="response_format unsupported")
    sent = _capture(monkeypatch, rejected, _ok())
    result = OpenAICompatibleProvider("http://host/v1", model="m").call("s", "u")

    assert result["content"] == {"title": "ok"}
    assert len(sent) == 2
    assert "response_format" not in sent[1]["json"]


def test_call_accepts_content_as_a_list_of_parts(monkeypatch):
    resp = _Resp(200, {"choices": [{"message": {"content": [
        {"type": "text", "text": '{"title": "ok"}'}]}}], "usage": {}})
    _capture(monkeypatch, resp)
    result = OpenAICompatibleProvider("http://host/v1", model="m").call("s", "u")
    assert result["content"] == {"title": "ok"}


def test_call_maps_rate_limit_errors_and_bad_json(monkeypatch):
    provider = OpenAICompatibleProvider("http://host/v1", model="m")

    _capture(monkeypatch, _Resp(429, {}, headers={"retry-after": "17"}))
    limited = provider.call("s", "u")
    assert limited["content"] is None
    assert limited["rate_limited"] is True
    assert limited["retry_after"] == 17

    _capture(monkeypatch, _Resp(500, {"error": {"message": "model overloaded"}}))
    failed = provider.call("s", "u")
    assert failed["content"] is None
    assert "500" in failed["error"] and "model overloaded" in failed["error"]

    _capture(monkeypatch, _ok("this is not json"))
    bad = provider.call("s", "u")
    assert bad["content"] is None
    assert bad["error"].startswith("JSON parse error")


def test_call_reports_a_timeout(monkeypatch):
    def boom(*_a, **_k):
        raise requests.Timeout()

    monkeypatch.setattr(f"{MODULE}.requests.post", boom)
    result = OpenAICompatibleProvider("http://host/v1", model="m").call("s", "u")
    assert result["content"] is None
    assert "timeout" in result["error"]


# --- provider: stream and health ------------------------------------------

def test_stream_parses_sse_deltas(monkeypatch):
    lines = [
        f"data: {json.dumps({'choices': [{'delta': {'content': chunk}}]})}".encode()
        for chunk in ('{"title": ', '"ok"}')
    ] + [b"data: [DONE]"]
    sent = _capture(monkeypatch, _Resp(200, lines=lines))
    chunks = list(OpenAICompatibleProvider("http://host/v1", model="m").stream("s", "u"))

    assert chunks == ['{"title": ', '"ok"}']
    assert sent[0]["json"]["stream"] is True


def test_stream_yields_an_error_prefix_on_http_failure(monkeypatch):
    _capture(monkeypatch, _Resp(503, {"error": {"message": "down"}}, text="down"))
    chunks = list(OpenAICompatibleProvider("http://host/v1", model="m").stream("s", "u"))
    assert len(chunks) == 1 and chunks[0].startswith("error: ")


def test_health_check_prefers_the_models_endpoint(monkeypatch):
    calls = []

    def fake_get(url, headers=None, timeout=None, **_):
        calls.append(url)
        return _Resp(200, {"data": [{"id": "m"}]})

    monkeypatch.setattr(f"{MODULE}.requests.get", fake_get)
    monkeypatch.setattr(f"{MODULE}.requests.post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("post must not be called")))
    assert OpenAICompatibleProvider("http://host/v1", model="m").health_check() is True
    assert calls == ["http://host/v1/models"]


def test_health_check_falls_back_to_a_chat_ping(monkeypatch):
    monkeypatch.setattr(f"{MODULE}.requests.get", lambda *a, **k: _Resp(404, {}))
    _capture(monkeypatch, _ok("hi"))
    assert OpenAICompatibleProvider("http://host/v1", model="m").health_check() is True


def test_local_provider_is_free_and_named():
    provider = OpenAICompatibleProvider("http://host/v1", model="m")
    assert provider.name == "openai-compatible"
    assert provider.cost_per_1k_input == 0.0


# --- config -----------------------------------------------------------------

def test_env_strips_the_value(monkeypatch):
    monkeypatch.setenv("OPENAI_COMPATIBLE_BASE_URL", " http://a/v1 ")
    assert _env("OPENAI_COMPATIBLE_BASE_URL") == "http://a/v1"


def test_generic_openai_env_names_are_not_read_as_aliases():
    """Only OPENAI_COMPATIBLE_* populates Config; generic OPENAI_* is ignored.

    Checked in a fresh interpreter so module-level Config is re-read from the
    controlled environment.
    """
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    base_env = {k: v for k, v in os.environ.items() if not k.startswith("OPENAI_")}
    code = (
        "from config import Config;"
        "print(repr((Config.OPENAI_COMPATIBLE_BASE_URL,"
        " Config.OPENAI_COMPATIBLE_MODEL, Config.OPENAI_COMPATIBLE_API_KEY)))"
    )

    def read_config(**values):
        out = subprocess.run([sys.executable, "-c", code], cwd=backend_dir,
                             env={**base_env, **values},
                             capture_output=True, text=True, timeout=30)
        assert out.returncode == 0, out.stderr
        return out.stdout.strip()

    # Generic names (often set for other tools) must not switch the provider.
    assert read_config(OPENAI_BASE_URL="http://generic/v1",
                       OPENAI_MODEL="generic-model",
                       OPENAI_API_KEY="generic-key") == "('', '', '')"
    # The prefixed names are the ones that count.
    assert read_config(OPENAI_COMPATIBLE_BASE_URL=" http://a/v1 ",
                       OPENAI_COMPATIBLE_MODEL="llama3.1",
                       OPENAI_COMPATIBLE_API_KEY="secret") == \
        "('http://a/v1', 'llama3.1', 'secret')"


# --- factory: chain inclusion and exclusivity -------------------------------

def test_local_model_runs_alone_with_no_external_keys(monkeypatch):
    _config(monkeypatch, OPENAI_COMPATIBLE_BASE_URL="http://localhost:11434/v1",
            OPENAI_COMPATIBLE_MODEL="llama3.1")

    chain = ProviderFactory.get_provider_chain()
    assert [p.name for p in chain] == ["openai-compatible"]
    assert chain[0].model == "llama3.1"
    assert ProviderFactory.get_primary_provider() is chain[0]


def test_local_model_disables_external_fallbacks(monkeypatch):
    _config(monkeypatch, GROQ_API_KEY="gsk-test", ANTHROPIC_API_KEY="sk-test",
            OPENAI_COMPATIBLE_BASE_URL="http://localhost:11434/v1",
            OPENAI_COMPATIBLE_MODEL="llama3.1")

    assert [p.name for p in ProviderFactory.get_provider_chain()] == ["openai-compatible"]
    assert ProviderFactory.get_primary_provider().name == "openai-compatible"
    assert ProviderFactory.get_fallback_provider("openai-compatible") is None


def test_chain_is_unchanged_when_the_local_model_is_not_configured(monkeypatch):
    _config(monkeypatch, GROQ_API_KEY="gsk-test", ANTHROPIC_API_KEY="sk-test")
    chain = ProviderFactory.get_provider_chain()
    assert [p.name for p in chain] == ["groq", "groq", "anthropic"]
    assert ProviderFactory.get_primary_provider().name == "groq"
    assert ProviderFactory.get_fallback_provider("groq").name == "anthropic"

    ProviderFactory.reset_cache()
    _config(monkeypatch, ANTHROPIC_API_KEY="sk-test")
    assert [p.name for p in ProviderFactory.get_provider_chain()] == ["anthropic"]

    ProviderFactory.reset_cache()
    _config(monkeypatch)
    with pytest.raises(RuntimeError, match="OPENAI_COMPATIBLE_BASE_URL"):
        ProviderFactory.get_provider_chain()


def test_a_base_url_without_a_model_does_not_enable_the_local_provider(monkeypatch):
    _config(monkeypatch, GROQ_API_KEY="gsk-test",
            OPENAI_COMPATIBLE_BASE_URL="http://localhost:11434/v1")
    assert "openai-compatible" not in [p.name for p in ProviderFactory.get_provider_chain()]


# --- streaming fallback -------------------------------------------------------

def test_streaming_local_failure_never_calls_an_external_fallback(monkeypatch):
    _config(monkeypatch, ANTHROPIC_API_KEY="sk-test",
            OPENAI_COMPATIBLE_BASE_URL="http://localhost:11434/v1",
            OPENAI_COMPATIBLE_MODEL="llama3.1")

    class FailingLocal:
        name = "openai-compatible"
        model = "llama3.1"

        def stream(self, system=None, user=None, max_tokens=4096, **_):
            yield "error: connection refused"

    called = []
    monkeypatch.setattr(llm_service.ProviderFactory, "get_primary_provider",
                        classmethod(lambda cls: FailingLocal()))
    monkeypatch.setattr(llm_service.ProviderFactory, "get_anthropic_provider",
                        classmethod(lambda cls: called.append(True)))

    events = [json.loads(e) for e in llm_service.analyze_logs_stream("ERROR boom")]
    assert events[-1] == {"status": "error", "message": "connection refused"}
    assert called == []


def test_streaming_groq_failure_still_falls_back_to_anthropic(monkeypatch):
    _config(monkeypatch, ANTHROPIC_API_KEY="sk-test")

    class FailingGroq:
        name = "groq"
        model = "openai/gpt-oss-120b"

        def stream(self, system=None, user=None, max_tokens=4096, **_):
            yield "error: timeout"

    class FakeAnthropic:
        name = "anthropic"
        model = "claude"

        def stream(self, system=None, user=None, max_tokens=4096, **_):
            yield json.dumps({"title": "ok", "timeline": [{"time": "10:00", "event": "boom"}],
                              "action_items": [{"description": "fix it"}]})

    monkeypatch.setattr(llm_service.ProviderFactory, "get_primary_provider",
                        classmethod(lambda cls: FailingGroq()))
    monkeypatch.setattr(llm_service.ProviderFactory, "get_anthropic_provider",
                        classmethod(lambda cls: FakeAnthropic()))

    events = [json.loads(e) for e in llm_service.analyze_logs_stream("ERROR boom")]
    assert "restarting" in [e.get("status") for e in events]
    assert events[-1]["status"] == "complete"
    assert events[-1]["postmortem"]["title"] == "ok"


# --- incomplete (empty) answers are rejected ---------------------------------
#
# With Ollama's default 4096-token context the ~4500-token prompt is silently
# truncated and the model can answer 200 with an empty postmortem. That must
# fail with a clear error, not be reported as a successful analysis.

@pytest.mark.parametrize("answer, missing", [
    ({}, ["title", "timeline", "action_items"]),
    ({"title": "  ", "timeline": [], "action_items": []}, ["title", "timeline", "action_items"]),
    ({"title": "only a title"}, ["timeline", "action_items"]),
    ({"title": "ok", "timeline": [], "action_items": []}, ["timeline", "action_items"]),
    ({"title": "  ", "timeline": [{"time": "10:00", "event": "boom"}],
      "action_items": [{"description": "fix it"}]}, ["title"]),
])
def test_analyze_logs_rejects_an_incomplete_postmortem(monkeypatch, answer, missing):
    monkeypatch.setattr(llm_service, "_call_llm", lambda system, user: json.loads(json.dumps(answer)))

    with pytest.raises(llm_service.IncompletePostmortemError) as exc:
        llm_service.analyze_logs("ERROR boom")

    message = str(exc.value)
    assert exc.value.missing == missing
    assert "incomplete postmortem" in message
    assert "OLLAMA_CONTEXT_LENGTH=16384" in message
    for field in missing:
        assert field in message


@pytest.mark.parametrize("answer", [
    # Maintainer case: empty timeline but 3 action items is a valid analysis.
    {"title": "Vague incident", "timeline": [],
     "action_items": [{"description": "clarify impact"}, {"description": "assign owner"},
                      {"description": "follow up"}]},
    # Symmetric case: timeline present, no action items yet.
    {"title": "ok", "timeline": [{"time": "10:00", "event": "boom"}], "action_items": []},
])
def test_analyze_logs_accepts_title_plus_one_of_timeline_or_action_items(monkeypatch, answer):
    monkeypatch.setattr(llm_service, "_call_llm", lambda system, user: json.loads(json.dumps(answer)))

    result = llm_service.analyze_logs("ERROR boom")

    assert result["title"] == answer["title"]


def test_streamed_empty_postmortem_is_an_error_not_complete(monkeypatch):
    class EmptyLocal:
        name = "openai-compatible"
        model = "llama3.1"

        def stream(self, system=None, user=None, max_tokens=4096, **_):
            yield "{}"

    monkeypatch.setattr(llm_service.ProviderFactory, "get_primary_provider",
                        classmethod(lambda cls: EmptyLocal()))

    events = [json.loads(e) for e in llm_service.analyze_logs_stream("ERROR boom")]

    assert [e.get("status") for e in events] == ["generating", "error"]
    assert "incomplete postmortem" in events[-1]["message"]
    assert "title" in events[-1]["message"]


def test_gunicorn_timeout_follows_the_provider_timeout():
    """Raising OPENAI_COMPATIBLE_TIMEOUT alone must not be cut off by gunicorn."""
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = "exec(open('gunicorn.conf.py').read()); print(timeout)"
    base_env = {k: v for k, v in os.environ.items()
                if k not in ("OPENAI_COMPATIBLE_TIMEOUT", "GUNICORN_TIMEOUT")}

    def read_timeout(**values):
        out = subprocess.run([sys.executable, "-c", code], cwd=backend_dir,
                             env={**base_env, **values},
                             capture_output=True, text=True, timeout=30)
        assert out.returncode == 0, out.stderr
        return int(out.stdout.strip())

    assert read_timeout() == 150                                  # defaults: 120 provider + 30 margin
    assert read_timeout(OPENAI_COMPATIBLE_TIMEOUT="300") == 330   # cold local model
    assert read_timeout(OPENAI_COMPATIBLE_TIMEOUT="300", GUNICORN_TIMEOUT="600") == 600
    assert read_timeout(OPENAI_COMPATIBLE_TIMEOUT="not-a-number") == 150


# --- end to end against a real local HTTP endpoint -----------------------------

class _LocalModelHandler(BaseHTTPRequestHandler):
    content = json.dumps({
        "title": "Local postmortem", "severity": "P2",
        "summary": "The payment service timed out.",
        "timeline": [{"time": "2026-01-01 10:00:01", "event": "payment timeout"}],
        "root_cause": "payment timeout",
        "impact": "checkout failed",
        "action_items": [{"description": "fix payment timeout", "priority": "HIGH", "owner": "backend"}],
    })

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        self.server.received.append((self.path, payload, dict(self.headers)))

        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for chunk in (self.content[:25], self.content[25:]):
                line = json.dumps({"choices": [{"delta": {"content": chunk}}]})
                self.wfile.write(f"data: {line}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            return

        body = json.dumps({
            "choices": [{"message": {"content": self.content}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def local_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LocalModelHandler)
    server.received = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def test_analysis_runs_end_to_end_against_a_local_model(local_server, monkeypatch):
    _config(monkeypatch, OPENAI_COMPATIBLE_BASE_URL=f"http://127.0.0.1:{local_server.server_address[1]}/v1",
            OPENAI_COMPATIBLE_MODEL="local-echo")
    logs = "2026-01-01 10:00:01 ERROR payment timeout\n2026-01-01 10:00:02 ERROR checkout 503"

    result = llm_service.analyze_logs(logs, language="en")
    assert result["title"] == "Local postmortem"

    path, payload, headers = local_server.received[-1]
    assert path == "/v1/chat/completions"
    assert payload["model"] == "local-echo"
    assert "payment timeout" in payload["messages"][1]["content"]
    assert "Authorization" not in headers

    events = [json.loads(e) for e in llm_service.analyze_logs_stream(logs, language="en")]
    assert events[-1]["status"] == "complete"
    assert events[-1]["postmortem"]["title"] == "Local postmortem"
    assert local_server.received[-1][1].get("stream") is True
