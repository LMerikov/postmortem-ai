"""Provider chain: fall through on errors, and report rate limits as 429."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import llm_service  # noqa: E402
from services.llm_service import RateLimitedError, _call_llm  # noqa: E402


class Fake:
    def __init__(self, name, result):
        self.name, self.model, self.result, self.calls = name, name, result, 0

    def call(self, **_):
        self.calls += 1
        return {"provider": self.name, **self.result}


def limited(seconds):
    return {"content": None, "error": "429", "rate_limited": True, "retry_after": seconds}


def chain(monkeypatch, *providers):
    monkeypatch.setattr(llm_service.ProviderFactory, "get_provider_chain", classmethod(lambda cls: list(providers)))


def test_falls_back_to_second_groq_model_when_first_is_rate_limited(monkeypatch):
    big, small = Fake("gpt-oss-120b", limited(40)), Fake("gpt-oss-20b", {"content": {"title": "ok"}, "error": None})
    chain(monkeypatch, big, small)
    assert _call_llm("s", "u") == {"title": "ok", "_model_fallback": True}
    assert big.calls == small.calls == 1


@pytest.mark.parametrize("first", [
    {"content": {"title": "ok"}, "error": None},
    {"content": None, "error": "bad json"},
])
def test_no_fallback_flag_unless_primary_hit_its_limit(monkeypatch, first):
    chain(monkeypatch, Fake("a", first), Fake("b", {"content": {"title": "ok"}, "error": None}))
    assert _call_llm("s", "u") == {"title": "ok"}


def test_all_rate_limited_raises_with_shortest_wait(monkeypatch):
    chain(monkeypatch, Fake("a", limited(40)), Fake("b", limited(12)))
    with pytest.raises(RateLimitedError) as exc:
        _call_llm("s", "u")
    assert exc.value.retry_after == 12


def test_non_rate_limit_failure_is_a_regular_error(monkeypatch):
    chain(monkeypatch, Fake("a", limited(40)), Fake("b", {"content": None, "error": "bad json"}))
    with pytest.raises(ValueError):
        _call_llm("s", "u")


def test_analyze_route_returns_429_with_retry_after(tmp_path, monkeypatch):
    import importlib
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "t.db"))
    for name in [m for m in sys.modules if m in ("config", "app") or m.startswith(("models", "routes", "services"))]:
        del sys.modules[name]
    app_module = importlib.import_module("app")
    app_module.limiter.enabled = False

    import routes.analyze as analyze_route

    def boom(_content, language="es"):
        raise analyze_route.RateLimitedError(17)

    monkeypatch.setattr(analyze_route, "analyze_logs", boom)
    logs = "2026-01-01 ERROR payment-service timeout\n2026-01-01 ERROR checkout 503\n" * 5
    resp = app_module.app.test_client().post(
        "/api/analyze", json={"content": logs}, headers={"X-Client-Id": "alice-0000000000000000"}
    )
    assert resp.status_code == 429
    assert resp.get_json() == {"error": "rate_limited", "retry_after": 17}
    assert resp.headers["Retry-After"] == "17"


def test_analyze_route_rejects_an_incomplete_postmortem_with_a_clear_error(tmp_path, monkeypatch):
    """An empty model answer (e.g. prompt truncated by a 4096-token context
    window) must not come back as a 200 postmortem."""
    import importlib
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "t2.db"))
    for name in [m for m in sys.modules if m in ("config", "app") or m.startswith(("models", "routes", "services"))]:
        del sys.modules[name]
    app_module = importlib.import_module("app")
    app_module.limiter.enabled = False

    import routes.analyze as analyze_route

    def incomplete(_content, language="es"):
        raise analyze_route.IncompletePostmortemError(["title", "timeline", "action_items"])

    monkeypatch.setattr(analyze_route, "analyze_logs", incomplete)
    logs = "2026-01-01 ERROR payment-service timeout\n2026-01-01 ERROR checkout 503\n" * 5
    resp = app_module.app.test_client().post(
        "/api/analyze", json={"content": logs}, headers={"X-Client-Id": "alice-0000000000000000"}
    )
    assert resp.status_code == 500
    body = resp.get_json()
    assert "incomplete postmortem" in body["error"]
    assert "title" in body["error"] and "timeline" in body["error"] and "action_items" in body["error"]
    assert "OLLAMA_CONTEXT_LENGTH=16384" in body["error"]


# --- streaming uses the same chain as the non-streaming path -------------------
#
# `/api/analyze` with `stream: true` used to stream from the primary provider and then jump
# straight to Anthropic, so `GROQ_FALLBACK_MODEL` was never tried and, without an
# ANTHROPIC_API_KEY, the caller got the SDK's authentication error instead of a message
# saying what to configure.

ANSWER = json.dumps({
    "title": "ok",
    "timeline": [{"time": "10:00", "event": "boom"}],
    "action_items": [{"description": "fix it"}],
})


class FakeStream:
    """Proveedor de streaming falso: emite `chunks`, o el `error` como los yielda GroqProvider."""

    def __init__(self, name, model, chunks=None, error=None):
        self.name, self.model, self.calls = name, model, 0
        self.chunks, self.error = list(chunks or []), error

    def stream(self, **_):
        self.calls += 1
        if self.error:
            yield f"error: {self.error}"
            return
        yield from self.chunks

    def user_char_budget(self, system):
        return None


def stream_chain(monkeypatch, *providers):
    monkeypatch.setattr(llm_service.ProviderFactory, "get_primary_provider",
                        classmethod(lambda cls: providers[0]))
    monkeypatch.setattr(llm_service.ProviderFactory, "get_provider_chain",
                        classmethod(lambda cls: list(providers)))
    monkeypatch.setattr(llm_service.ProviderFactory, "openai_compatible_configured",
                        classmethod(lambda cls: False))


def test_stream_falls_back_to_the_second_groq_model(monkeypatch):
    big = FakeStream("groq", "openai/gpt-oss-120b", error="429 rate limit reached")
    small = FakeStream("groq", "openai/gpt-oss-20b", chunks=[ANSWER[:24], ANSWER[24:]])
    stream_chain(monkeypatch, big, small)

    events = [json.loads(e) for e in llm_service.analyze_logs_stream("ERROR pool exhausted")]
    assert "restarting" in [e.get("status") for e in events]
    assert events[-1]["status"] == "complete"
    assert events[-1]["postmortem"]["title"] == "ok"
    assert big.calls == small.calls == 1


def test_stream_does_not_touch_the_fallback_when_the_primary_answers(monkeypatch):
    primary = FakeStream("groq", "openai/gpt-oss-120b", chunks=[ANSWER])
    fallback = FakeStream("groq", "openai/gpt-oss-20b", chunks=[ANSWER])
    stream_chain(monkeypatch, primary, fallback)

    events = [json.loads(e) for e in llm_service.analyze_logs_stream("ERROR pool exhausted")]
    assert events[-1]["status"] == "complete"
    assert primary.calls == 1 and fallback.calls == 0


def test_stream_reports_every_provider_error_and_how_to_add_anthropic(monkeypatch):
    stream_chain(monkeypatch,
                 FakeStream("groq", "openai/gpt-oss-120b", error="429 rate limit reached"),
                 FakeStream("groq", "openai/gpt-oss-20b", error="503 service unavailable"))

    events = [json.loads(e) for e in llm_service.analyze_logs_stream("ERROR pool exhausted")]
    message = events[-1]["message"]
    assert events[-1]["status"] == "error"
    assert "openai/gpt-oss-120b" in message and "openai/gpt-oss-20b" in message
    assert "429 rate limit reached" in message and "503 service unavailable" in message
    assert "ANTHROPIC_API_KEY" in message


def test_stream_without_any_provider_says_what_to_configure(monkeypatch):
    def none_configured(cls):
        raise RuntimeError("No LLM providers disponibles. Configura GROQ_API_KEY, "
                           "ANTHROPIC_API_KEY o un modelo local.")

    monkeypatch.setattr(llm_service.ProviderFactory, "get_primary_provider",
                        classmethod(none_configured))

    events = [json.loads(e) for e in llm_service.analyze_logs_stream("ERROR pool exhausted")]
    assert events[-1]["status"] == "error"
    assert "GROQ_API_KEY" in events[-1]["message"]
