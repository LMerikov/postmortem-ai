"""Reducing long logs to the model's budget without losing the lines that explain the incident."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prompts.analyze import ANALYZE_USER_PROMPT, build_system_prompt  # noqa: E402
from services import llm_service  # noqa: E402
from services.log_parser import preprocess  # noqa: E402
from services.log_reduction import collapse_repeats, reduce_log  # noqa: E402
from services.providers.groq_provider import GroqProvider  # noqa: E402
from services.verification import verify_postmortem  # noqa: E402

EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "..", "examples", "logs")
BUDGET = 2700


def _example(name):
    with open(os.path.join(EXAMPLES, name)) as f:
        return [line for line in f.read().splitlines() if line.strip()]


def _noise(i):
    """Realistic INFO/DEBUG noise with changing numbers, times and IDs."""
    ts = f"2026-09-22 10:{i % 60:02d}:{(i * 7) % 60:02d}"
    return [
        f"{ts} INFO  [api] GET /api/orders/{1000 + i * 13} 200 {i % 90 + 2}ms req={i * 7919:012x}",
        f"{ts} INFO  [health] liveness ok pod=api-{i % 6 + 1}",
        f"{ts} DEBUG [cache] hit key=user:{5000 + i * 31}",
    ][i % 3]


def _buried(core, noise_per_line):
    """The incident lines of an example log, each preceded by `noise_per_line` noise lines."""
    out, n = [], 0
    for line in core:
        for _ in range(noise_per_line):
            out.append(_noise(n))
            n += 1
        out.append(line)
    return "\n".join(out)


def _signal(lines):
    return [line for line in lines if any(level in line for level in ("WARN", "ERROR", "FATAL"))]


def test_a_log_that_fits_is_sent_unchanged():
    text = "\n".join(_example("05-queue-backlog.log"))
    assert reduce_log(text, len(text)) == (text, None)


@pytest.mark.parametrize("example", ["05-queue-backlog.log", "03-tls-certificate-expired.log"])
def test_an_incident_buried_in_noise_reaches_the_model(example):
    core = _example(example)
    text = _buried(core, 40)
    reduced, info = reduce_log(text, BUDGET)

    assert len(reduced) <= BUDGET
    for line in _signal(core):
        assert line in reduced.splitlines()
    assert info["signal_lines"] == info["signal_lines_sent"] == len(_signal(core))
    assert info["original_lines"] == len(text.splitlines())
    assert info["collapsed_lines"] > 0


def test_change_lines_without_a_level_are_kept():
    core = _example("05-queue-backlog.log")
    change = next(line for line in core if "WORKER_CONCURRENCY changed" in line)
    reduced, _ = reduce_log(_buried(core, 40), BUDGET)
    assert change in reduced


def test_repeated_lines_become_one_line_and_a_marker():
    lines = [_noise(i * 3) for i in range(30)]  # same template, different values
    out, collapsed = collapse_repeats(lines)
    assert out[0] == lines[0]
    assert out[1] == "[... line above repeated 29 more times, last at 2026-09-22 10:27:09 ...]"
    assert len(out) == 2
    assert collapsed == 29


def test_warnings_with_different_values_are_never_merged():
    lines = [f"2026-09-22 10:0{i}:00 WARN [queue] depth={100 * (i + 1)}" for i in range(5)]
    out, collapsed = collapse_repeats(lines)
    assert out == lines
    assert collapsed == 0


def test_kept_lines_stay_in_their_original_order():
    text = _buried(_example("01-db-pool-exhausted.log") + _example("04-total-outage-data-loss.log"), 30)
    reduced, _ = reduce_log(text, BUDGET)
    original = text.splitlines()
    positions = [original.index(line) for line in reduced.splitlines() if not line.startswith("[... ")]
    assert positions == sorted(positions)


def test_errors_win_over_info_when_even_unique_lines_do_not_fit():
    info = [f"2026-09-22 10:00:{i:02d} INFO [svc-{i}] step {chr(65 + i % 26) * 40} done" for i in range(60)]
    errors = [f"2026-09-22 10:01:{i:02d} ERROR [db] connection refused host=db-{i}" for i in range(5)]
    lines = info[:30] + errors + info[30:]
    reduced, info_out = reduce_log("\n".join(lines), 1500)

    assert len(reduced) <= 1500
    assert all(e in reduced for e in errors)
    assert "lines omitted" in reduced
    assert info_out["omitted_lines"] > 0


def test_traceback_lines_follow_their_error():
    trace = [
        "2026-09-22 10:00:00 ERROR [worker] job failed",
        "Traceback (most recent call last):",
        '  File "worker.py", line 42, in run',
        "    conn = pool.get()",
        "PoolTimeout: no connection available",
    ]
    filler = [f"2026-09-22 09:{i % 60:02d}:00 INFO [svc] unique step {i} {'x' * (i % 7)}{chr(65 + i % 26) * 30}"
              for i in range(80)]
    reduced, _ = reduce_log("\n".join(filler[:40] + trace + filler[40:]), 1500)
    for line in trace[:4]:
        assert line in reduced


def test_a_single_huge_line_is_cut_to_the_budget():
    text = "ERROR " + "x" * 10000
    reduced, info = reduce_log(text, 1000)
    assert len(reduced) <= 1000
    assert reduced.startswith("ERROR ")
    assert info["original_chars"] == len(text)


def test_preprocess_reports_the_reduction():
    text = _buried(_example("05-queue-backlog.log"), 40)
    parsed = preprocess(text, BUDGET)
    assert parsed["reduction"]["sent_chars"] == len(parsed["content"])
    assert preprocess("2026-09-22 10:00:00 ERROR boom")["reduction"] is None


# --- integration with the provider budget and the analysis -----------------------------------

@pytest.fixture
def groq_primary(monkeypatch):
    provider = GroqProvider("test", tpm_limit=8000)
    monkeypatch.setattr(llm_service.ProviderFactory, "get_primary_provider", classmethod(lambda cls: provider))
    return provider


def test_reduced_log_is_not_cut_again_by_the_groq_budget(groq_primary):
    system, user, reduction = llm_service._prepare(_buried(_example("03-tls-certificate-expired.log"), 60), "es")
    assert reduction is not None
    fitted, _ = groq_primary._fit_budget(system, user, 4096)
    assert fitted == user


def test_budget_without_a_per_minute_limit_uses_the_default(monkeypatch):
    provider = GroqProvider("test", tpm_limit=0)
    monkeypatch.setattr(llm_service.ProviderFactory, "get_primary_provider", classmethod(lambda cls: provider))
    assert provider.user_char_budget("system") is None
    assert llm_service._log_char_budget("system") == 12000


def test_budget_when_no_provider_is_configured(monkeypatch):
    def missing(cls):
        raise RuntimeError("no providers")
    monkeypatch.setattr(llm_service.ProviderFactory, "get_primary_provider", classmethod(missing))
    assert llm_service._log_char_budget("system") == 12000


def test_budget_leaves_room_for_the_prompt_template(groq_primary):
    system = build_system_prompt("es")
    budget = llm_service._log_char_budget(system)
    user = ANALYZE_USER_PROMPT.format(user_input="x" * budget)
    assert groq_primary._fit_budget(system, user, 4096)[0] == user


def test_analysis_says_the_log_was_reduced(groq_primary, monkeypatch):
    seen = {}

    def fake_llm(system, user, max_tokens=4096):
        seen["user"] = user
        return json.dumps({"title": "ok", "timeline": [{"time": "10:00", "event": "boom"}],
                           "action_items": [{"description": "fix it"}]})

    monkeypatch.setattr(llm_service, "_call_llm", fake_llm)
    text = _buried(_example("05-queue-backlog.log"), 40)
    result = llm_service.analyze_logs(text, language="es")

    assert result["title"] == "ok"
    assert result["_input_reduction"]["original_lines"] == len(text.splitlines())
    assert "WORKER_CONCURRENCY changed" in seen["user"]
    # The verification keeps the notice: it checks quotes against the full original log.
    assert verify_postmortem(result, text, "es")["_input_reduction"] == result["_input_reduction"]


def test_short_analysis_has_no_reduction_notice(groq_primary, monkeypatch):
    monkeypatch.setattr(llm_service, "_call_llm", lambda *a, **k: {
        "title": "ok", "timeline": [{"time": "10:00", "event": "boom"}],
        "action_items": [{"description": "fix it"}]})
    assert "_input_reduction" not in llm_service.analyze_logs("2026-09-22 10:00:00 ERROR boom")


def test_streamed_analysis_says_the_log_was_reduced(groq_primary, monkeypatch):
    complete = json.dumps({"title": "ok", "timeline": [{"time": "10:00", "event": "boom"}],
                           "action_items": [{"description": "fix it"}]})
    monkeypatch.setattr(groq_primary, "stream", lambda **_: iter([complete[:20], complete[20:]]))
    text = _buried(_example("05-queue-backlog.log"), 40)
    events = [json.loads(e) for e in llm_service.analyze_logs_stream(text, language="es")]
    complete = events[-1]
    assert complete["status"] == "complete"
    assert complete["postmortem"]["_input_reduction"]["signal_lines_sent"] == 4


@pytest.mark.parametrize("budget", [600, 1000, 1500, 2700, 5000])
def test_output_never_exceeds_the_budget(budget):
    text = _buried(_example("01-db-pool-exhausted.log") + _example("02-memory-leak-oomkilled.log")
                   + _example("04-total-outage-data-loss.log"), 25)
    reduced, _ = reduce_log(text, budget)
    assert len(reduced) <= budget
    assert "[... cut ...]" not in reduced
