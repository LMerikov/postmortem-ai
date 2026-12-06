"""Local noise filter (services/local_filtering.py).

The filter's output decides whether the model is called, gives the local severity that
is logged, and is the input of the cache lookup. The model itself always receives the
whole log, with secrets masked (see test_model_receives_the_whole_log).

Two kinds of tests:
- Characterization: they pin what the filter does today on the example and demo logs,
  so a later change that alters what reaches the model shows up as a failure.
- Known bugs: marked xfail(strict=True). They fail today on purpose. When a fix lands,
  pytest reports them as XPASS, and the marker has to be removed in the same PR.

All logs are fictional.
"""
import glob
import importlib
import json
import os
import re
import sys

import pytest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(BACKEND)
sys.path.insert(0, BACKEND)

from services.local_filtering import LocalFilter, process_with_local_filter  # noqa: E402


def _example_logs():
    paths = sorted(glob.glob(os.path.join(REPO, "examples", "logs", "*.log")))
    return [(os.path.basename(p), open(p, encoding="utf-8").read()) for p in paths]


def _demo_logs():
    paths = sorted(glob.glob(os.path.join(BACKEND, "demo", "*.json")))
    return [(os.path.basename(p), json.load(open(p, encoding="utf-8"))["logs"]) for p in paths]


def _non_empty(text):
    return [line for line in text.split("\n") if line.strip()]


# What the filter produces today for each fixture: (severity, lines kept).
# Every fixture reaches the model.
CURRENT = {
    "01-db-pool-exhausted.log": ("P0", 8),
    "02-memory-leak-oomkilled.log": ("P0", 10),
    "03-tls-certificate-expired.log": ("P2", 5),
    "04-total-outage-data-loss.log": ("P1", 8),
    "05-queue-backlog.log": ("P2", 4),
    "00-checkout-stripe-timeout.json": ("P1", 7),
    "01-db-pool-exhausted.json": ("P0", 8),
    "02-memory-leak-oomkilled.json": ("P0", 10),
    "03-tls-certificate-expired.json": ("P2", 5),
    "04-total-outage-data-loss.json": ("P1", 8),
    "05-queue-backlog.json": ("P2", 4),
}

FIXTURES = _example_logs() + _demo_logs()


def test_every_fixture_is_covered():
    assert sorted(name for name, _ in FIXTURES) == sorted(CURRENT)


# --- Characterization: fixtures -------------------------------------------------------

@pytest.mark.parametrize("name,log", FIXTURES, ids=[name for name, _ in FIXTURES])
def test_fixture_reaches_the_model(name, log):
    postmortem, should_call_llm, severity, filtered = process_with_local_filter(log, "es")
    assert should_call_llm is True
    assert postmortem is None
    assert (severity, len(_non_empty(filtered))) == CURRENT[name]


@pytest.mark.parametrize("name,log", FIXTURES, ids=[name for name, _ in FIXTURES])
def test_error_lines_survive_the_filter(name, log):
    """Every ERROR/FATAL/CRITICAL line still reaches the model (timestamps aside)."""
    _, _, _, filtered = process_with_local_filter(log, "es")
    for line in _non_empty(log):
        if not re.search(r"\b(ERROR|FATAL|CRITICAL)\b", line):
            continue
        cleaned = LocalFilter.clean(line)
        assert cleaned in filtered, line


@pytest.mark.parametrize("name,log", FIXTURES, ids=[name for name, _ in FIXTURES])
def test_info_and_debug_lines_are_dropped(name, log):
    _, _, _, filtered = process_with_local_filter(log, "es")
    for line in _non_empty(filtered):
        first_level = re.search(r"\b(?:INFO|DEBUG|TRACE|ERROR|WARN|WARNING|FATAL|CRITICAL)\b", line)
        assert first_level is None or first_level.group(0) not in ("INFO", "DEBUG", "TRACE"), line


# --- Characterization: building blocks ------------------------------------------------

@pytest.mark.parametrize("value,placeholder", [
    ("d41d8cd98f00b204e9800998ecf8427e", "[HASHES]"),
    ("123e4567-e89b-12d3-a456-426614174000", "[UUIDS]"),
    ("0x7ffd5e8c", "[MEMORY_ADDRESSES]"),
    ("2026-01-01 12:00:01.123", "[TIMESTAMPS_PRECISE]"),
])
def test_clean_replaces_values_with_placeholders(value, placeholder):
    assert LocalFilter.clean(f"ERROR at {value} done") == f"ERROR at {placeholder} done"


def test_timestamp_without_fraction_is_kept():
    line = "2026-01-01 12:00:01 ERROR timeout"
    assert LocalFilter.clean(line) == line


def test_long_lines_are_truncated():
    line = "ERROR " + "x" * 400
    filtered = LocalFilter.filter_noise(line)
    assert filtered == line[:300] + "... [truncated]"


@pytest.mark.parametrize("content,expected", [
    ("FATAL: disk failure", "P0"),
    ("pod OOMKilled", "P0"),
    ("ERROR a\nERROR b\nERROR c\nERROR d", "P1"),
    ("upstream timed out", "P1"),
    ("ERROR single failure", "P2"),
    ("WARN a\nWARN b\nWARN c\nWARN d", "P2"),
    ("WARN slow response", "P3"),
    ("all good", "P3"),
])
def test_local_severity(content, expected):
    assert LocalFilter.estimate_severity_local(content)[0] == expected


@pytest.mark.parametrize("language,title", [
    ("es", "Evento Rutinario - Severidad P3"),
    ("en", "Routine Event - Severity P3"),
    ("fr", "Evento Rutinario - Severidad P3"),  # unknown languages fall back to Spanish
])
def test_short_input_gets_a_local_postmortem(language, title):
    postmortem, should_call_llm, severity, _ = process_with_local_filter("hello", language)
    assert should_call_llm is False
    assert severity == "P3"
    assert postmortem["title"] == title
    assert postmortem["timeline"] == []
    assert postmortem["_meta"]["generated_locally"] is True
    assert postmortem["language"] == ("en" if language == "en" else "es")


def test_info_only_log_skips_the_model():
    """Pure INFO/DEBUG noise keeps skipping the model (issue #44)."""
    log = "\n".join(f"2026-01-01 12:00:0{i} INFO request ok" for i in range(9))
    _, should_call_llm, _, _ = process_with_local_filter(log, "es")
    assert should_call_llm is False


# --- What reaches the model -----------------------------------------------------------

@pytest.mark.parametrize("stream", [False, True])
def test_model_receives_the_whole_log(tmp_path, monkeypatch, stream):
    """INFO lines, precise timestamps and UUIDs are only removed from the filter's copy."""
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("DEMO_MODE", "false")
    for name in [m for m in sys.modules if m in ("config", "app") or m.startswith(("models", "routes", "services"))]:
        del sys.modules[name]
    app_module = importlib.import_module("app")
    app_module.limiter.enabled = False
    import routes.analyze as analyze_route

    seen = []
    postmortem = {"title": "Checkout errors", "severity": "P1", "summary": "s"}

    def fake_analyze(content, language="es"):
        seen.append(content)
        return postmortem

    def fake_stream(content, language="es"):
        seen.append(content)
        yield json.dumps({"status": "complete", "postmortem": postmortem})

    monkeypatch.setattr(analyze_route, "analyze_logs", fake_analyze)
    monkeypatch.setattr(analyze_route, "analyze_logs_stream", fake_stream)
    logs = "\n".join([
        "2026-09-14T03:00:08.102Z INFO [orders-api] request 123e4567-e89b-12d3-a456-426614174000 started",
        "2026-09-14T03:00:09.415Z ERROR [orders-api] POST /api/checkout 500",
        "2026-09-14T03:00:09.877Z ERROR [orders-api] POST /api/checkout 500",
    ])

    resp = app_module.app.test_client().post(
        "/api/analyze", json={"content": logs, "stream": stream},
        headers={"X-Client-Id": "alice-0000000000000000"},
    )
    resp.get_data()

    assert resp.status_code == 200
    assert seen == [logs]


# --- Noise lines -----------------------------------------------------------------------

@pytest.mark.parametrize("line,kept", [
    # The line's level comes first; a later INFO/DEBUG is part of the message.
    ("2026-01-01 12:00:01 ERROR payment failed: upstream INFO: retry exhausted", True),
    ("2026-01-01 12:00:01 [WARN] cache returned [DEBUG] payload", True),
    ("FATAL worker died, last TRACE: none", True),
    # A noise level that comes first still wins, as before.
    ("2026-01-01 12:00:01 INFO request ok", False),
    ("2026-01-01 12:00:01 [DEBUG] retrying after ERROR 500", False),
    ("INFO: user opened the WARNING page", False),
    # No level at all: kept, as before.
    ("connection pool exhausted", True),
])
def test_noise_is_decided_by_the_first_level(line, kept):
    assert (LocalFilter.filter_noise(line) == line) is kept


# --- Whether to call the model (issue #44) ---------------------------------------------

@pytest.mark.parametrize("content", [
    # Only INFO and a few WARN lines: a slow queue backlog
    "\n".join([
        "2026-01-01 10:00:00 INFO [worker] processed batch 1",
        "2026-01-01 10:05:00 WARN [queue] backlog 12000 messages, consumer lag 9m",
        "2026-01-01 10:10:00 WARN [queue] backlog 25000 messages, consumer lag 18m",
        "2026-01-01 10:15:00 INFO [worker] processed batch 2",
    ]),
    # Free-text description with no log levels
    "Since this morning's deploy the invoice emails arrive hours late and customers "
    "are calling support. Nothing changed in the mail provider.",
    # A short log with a single ERROR line
    "2026-01-01 10:00:00 INFO [api] start\n"
    "2026-01-01 10:00:05 ERROR [api] payment provider returned 503 for all requests",
    # A single short WARN or ERROR line
    "WARN slow response",
    "ERROR 503",
    # Short descriptions that still say something
    "checkout API down since deploy",
    "el checkout falla desde el despliegue",
    # A timeout without any level (local severity P1)
    "upstream timed out",
])
def test_real_incidents_reach_the_model(content):
    postmortem, should_call_llm, _, _ = process_with_local_filter(content, "en")
    assert should_call_llm is True
    assert postmortem is None


@pytest.mark.parametrize("content", [
    "",
    "   \n  ",
    "hello",
    "test test",
    "probando la app",
    "2026-01-01 12:00:00 INFO health check ok\n2026-01-01 12:00:01 DEBUG ping\n[TRACE] tick",
    "[INFO] Server started OK\n[DEBUG] Ready",
])
def test_noise_and_empty_input_stay_local(content):
    postmortem, should_call_llm, _, _ = process_with_local_filter(content, "en")
    assert should_call_llm is False
    assert postmortem["_meta"]["generated_locally"] is True


# --- System failures (P0) are matched as whole words ------------------------------------

@pytest.mark.parametrize("content", [
    "WARN meeting room booking service slow",
    "WARN user profile skilled field missing",
    "WARN zoom integration token expires soon",
    "WARN bloom filter false positive rate 2%",
    "ERROR boom: unexpected payload",
])
def test_words_containing_oom_or_killed_are_not_p0(content):
    assert LocalFilter.estimate_severity_local(content)[0] != "P0"


@pytest.mark.parametrize("content", [
    "ERROR java.lang.OutOfMemoryError: Java heap space",
    "kernel: Out of memory: Killed process 1234 (java)",
    "pod api-7f9 terminated, reason: OOMKilled",
    "oom-killer invoked for cgroup /kubepods/api",
    "worker exited with SIGKILL",
    "segfault at 0000000000000000 ip 00007f",
    "Killed",
])
def test_system_failures_are_p0(content):
    assert LocalFilter.estimate_severity_local(content)[0] == "P0"


@pytest.mark.parametrize("line", [
    '{"level":"info","msg":"health check ok"}',
    '{"level": "DEBUG", "msg": "tick"}',
    '{"time":"2026-01-01T10:00:00Z","severity":"INFO","message":"request served"}',
    '{"log.level":"trace","message":"span closed"}',
    '{"msg":"retry after ERROR","level":"info"}',
    'time=2026-01-01T10:00:00Z level=info msg="cache warm"',
    'level="debug" msg=tick',
    '2026-01-01 10:00:00\tINFO\tstarted worker pool',
    'INFO started',
    'DEBUG tick',
])
def test_structured_and_tab_separated_noise_is_noise(line):
    assert LocalFilter.is_noise_line(line)


@pytest.mark.parametrize("line", [
    '{"level":"error","msg":"db down"}',
    '{"msg":"level=info set by user","level":"error"}',
    'level=warn msg="disk 90%"',
    '2026-01-01 10:00:00\tERROR\tpool exhausted',
    'ERROR failed to load INFO panel',
    '2026-01-01 10:00:00 WARN [x] INFO: cache cold',
    'loglevel changed to debug by admin',
    'PagerDuty alert severity: info',
    'USERINFO: missing',
])
def test_structured_signal_lines_are_kept(line):
    assert not LocalFilter.is_noise_line(line)


def test_a_json_log_with_only_info_stays_local():
    """Before, JSON lines were never noise, so a log of only "level":"info" was sent to the model."""
    log = "\n".join(f'{{"level":"info","msg":"health check ok for pod {i}"}}' for i in range(20))
    postmortem, should_call_llm, _, _ = process_with_local_filter(log, "en")
    assert should_call_llm is False
    assert postmortem["_meta"]["generated_locally"] is True


def test_a_json_log_with_an_error_reaches_the_model():
    lines = [f'{{"level":"info","msg":"request {i} ok"}}' for i in range(10)]
    lines.insert(5, '{"level":"error","msg":"payment provider returned 503"}')
    _, should_call_llm, _, filtered = process_with_local_filter("\n".join(lines), "en")
    assert should_call_llm is True
    assert filtered.strip() == '{"level":"error","msg":"payment provider returned 503"}'


def test_a_short_word_containing_oom_stays_local():
    """Before the fix, "zoom" counted as OOM, so a two-word greeting was sent to the model as P0."""
    postmortem, should_call_llm, severity, _ = process_with_local_filter("zoom meeting", "en")
    assert severity != "P0"
    assert should_call_llm is False
    assert postmortem["_meta"]["generated_locally"] is True
