"""Checking the model's answer against the log (services/verification.py).

The model is never called here: real answers captured from it are in fixtures/model_responses.json.
All logs are fictional.
"""
import importlib
import json
import os
import sys

import pytest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

from services.verification import (  # noqa: E402
    CONFIDENCE_CAP, CONFIDENCE_CAP_NO_EVIDENCE, TEXT, Source, quote_in_source, verify_postmortem,
)

with open(os.path.join(BACKEND, "tests", "fixtures", "model_responses.json"), encoding="utf-8") as f:
    CAPTURED = {case["id"]: case for case in json.load(f)["cases"]}

LOG = "\n".join([
    "2026-01-01 10:00:00 INFO [api] start",
    "2026-01-01 10:05:00 WARN [queue] backlog 12000 messages, consumer lag 9m",
    "2026-01-01 10:10:05 ERROR [api] payment provider returned 503 for all requests",
    "2026-01-01 10:12:00 INFO [deploy] rollback to v2.4.0 finished",
])


def _verify(postmortem, language="es", log=LOG):
    return verify_postmortem(postmortem, log, language)


# --- Real model answers --------------------------------------------------------------

@pytest.mark.parametrize("case_id", ["warn_only_backlog", "single_error_line", "info_noise_only"])
def test_grounded_answers_are_left_alone(case_id):
    case = CAPTURED[case_id]
    result = verify_postmortem(case["response"], case["input"], case["language"])
    assert result["_verification"]["removed_count"] == 0
    assert result["_verification"]["unverified_mentions"] == []
    assert {k: v for k, v in result.items() if k != "_verification"} == case["response"]


def test_invented_log_lines_from_a_free_text_description_are_removed():
    case = CAPTURED["free_text_description"]
    original = case["response"]
    result = verify_postmortem(original, case["input"], case["language"])
    check = result["_verification"]

    assert result["evidence_lines"] == []
    assert len(check["removed"]["evidence_lines"]) == len(original["evidence_lines"])
    assert result["timeline"] == []
    assert len(check["removed"]["timeline"]) == len(original["timeline"])
    assert result["actions_taken"] == [TEXT["es"]["no_actions"]]
    assert "EVIDENCIA: " + TEXT["es"]["no_evidence"] in result["root_cause"]
    assert "EmailJob scheduled" not in result["root_cause"]
    assert "2.3.1" in check["unverified_mentions"]
    assert result["confidence_level"] == f"{CONFIDENCE_CAP_NO_EVIDENCE}%"
    assert check["confidence_capped_from"] == original["confidence_level"]
    # The rest of the analysis is kept: only what can be checked is touched.
    assert result["title"] == original["title"]
    assert result["summary"] == original["summary"]


def test_the_original_answer_is_not_modified():
    case = CAPTURED["free_text_description"]
    before = json.dumps(case["response"], sort_keys=True)
    verify_postmortem(case["response"], case["input"], "es")
    assert json.dumps(case["response"], sort_keys=True) == before


# --- Quotes ---------------------------------------------------------------------------

@pytest.mark.parametrize("quote", [
    "2026-01-01 10:05:00 WARN [queue] backlog 12000 messages, consumer lag 9m",
    "[2026-01-01 10:05:00 WARN [queue] backlog 12000 messages, consumer lag 9m]",
    '"payment provider returned 503 for all requests"',
    "“payment provider returned 503”",
    "[10:10] payment provider returned 503",
    "- WARN   [queue]  BACKLOG 12000 messages",
    "backlog 12000 messages ... consumer lag 9m",
    "2026-01-01T10:10:05Z ERROR [api] payment provider returned 503 for all requests",
    "payment provider returned 503 for all requests.",
    "consumer lag 9m ... backlog 12000 messages",  # same line, reordered
    "2026-01-01 10:05:00 WARN queue backlog 12000 messages",  # brackets dropped
    "WARN [queue] consumer lag 9m, backlog 12000",  # fields reordered and cut
    "2026-1-1 10:5:00 WARN backlog 12000",  # numbers without leading zeros
])
def test_quotes_found_in_the_log(quote):
    assert quote_in_source(quote, Source(LOG))


@pytest.mark.parametrize("quote", [
    "2026-01-01 10:07:00 ERROR [db] connection pool exhausted",
    "payment provider returned 503 ... backlog 12000 messages",  # two lines, out of order
    "backlog 12000 messages, consumer lag 19m",  # one number changed
    "payment provider returned 500 for all requests",
    "[14:30] Rollback initiated to version 2.3.0",
])
def test_quotes_not_in_the_log(quote):
    assert not quote_in_source(quote, Source(LOG))


def test_evidence_lines_keep_only_real_quotes():
    result = _verify({
        "evidence_lines": [
            "2026-01-01 10:05:00 WARN [queue] backlog 12000 messages, consumer lag 9m",
            "2026-01-01 10:07:00 ERROR [db] connection pool exhausted",
        ],
        "confidence_level": "90%",
    })
    assert result["evidence_lines"] == ["2026-01-01 10:05:00 WARN [queue] backlog 12000 messages, consumer lag 9m"]
    assert result["_verification"]["removed"]["evidence_lines"] == ["2026-01-01 10:07:00 ERROR [db] connection pool exhausted"]
    assert result["confidence_level"] == f"{CONFIDENCE_CAP}%"


# --- Root cause -----------------------------------------------------------------------

def test_root_cause_keeps_real_quotes_and_drops_invented_ones():
    root_cause = (
        "TRIGGER INICIAL: proveedor caído. CASCADA: 503 → pagos fallan. "
        'EVIDENCIA: [2026-01-01 10:10:05 ERROR [api] payment provider returned 503 for all requests]; '
        '[10:07] "connection pool exhausted". CONCLUSIÓN: falta circuit breaker.'
    )
    result = _verify({"root_cause": root_cause})
    assert result["root_cause"] == (
        "TRIGGER INICIAL: proveedor caído. CASCADA: 503 → pagos fallan. "
        "EVIDENCIA: [2026-01-01 10:10:05 ERROR [api] payment provider returned 503 for all requests]. "
        "CONCLUSIÓN: falta circuit breaker."
    )
    assert result["_verification"]["removed"]["root_cause_evidence"] == ["connection pool exhausted"]


def test_english_root_cause_without_any_real_quote():
    result = _verify({"root_cause": 'TRIGGER: x. EVIDENCE: "disk full on node-3". CONCLUSION: y.'}, language="en")
    assert result["root_cause"] == "TRIGGER: x. EVIDENCE: " + TEXT["en"]["no_evidence"] + " CONCLUSION: y."


def test_unquoted_log_line_in_evidence_is_checked():
    real = _verify({"root_cause": "EVIDENCIA: 2026-01-01 10:05:00 WARN [queue] backlog 12000 messages. CONCLUSIÓN: z."})
    invented = _verify({"root_cause": "EVIDENCIA: 2026-01-01 10:06:00 WARN [queue] backlog 99999 messages. CONCLUSIÓN: z."})
    assert real["_verification"]["removed_count"] == 0
    assert invented["_verification"]["removed"]["root_cause_evidence"]


def test_root_cause_prose_without_quotes_is_left_alone():
    root_cause = "TRIGGER INICIAL: x. EVIDENCIA: no hay líneas de log suficientes. CONCLUSIÓN: y."
    assert _verify({"root_cause": root_cause})["root_cause"] == root_cause


QUEUE_LOG = open(os.path.join(os.path.dirname(BACKEND), "examples", "logs", "05-queue-backlog.log"),
                 encoding="utf-8").read()


def test_quoted_line_with_a_long_tag_inside_is_kept():
    """Regression seen live: "[invoice-worker]" inside a quoted line was cut out as a quote of
    its own, so the real line no longer matched, was removed and confidence fell from 92% to 50%."""
    root_cause = (
        "TRIGGER INICIAL: x. EVIDENCIA: "
        '"2026-09-22 10:07:01 ERROR [invoice-worker] delivery SLA exceeded for synthetic order '
        'fixture-001 elapsed_s=360 sla_s=300"; '
        '"2026-09-22 10:08:21 INFO  [ops] config diff found: WORKER_CONCURRENCY changed from 8 to 1 during rollout". '
        "CONCLUSIÓN: y."
    )
    result = verify_postmortem({"root_cause": root_cause, "confidence_level": "92%"}, QUEUE_LOG, "es")
    assert result["_verification"]["removed_count"] == 0
    assert result["root_cause"] == root_cause
    assert result["confidence_level"] == "92%"


def test_invented_quoted_line_with_a_tag_inside_is_still_removed():
    root_cause = 'EVIDENCIA: "2026-09-22 10:07:30 ERROR [invoice-worker] mail provider down". CONCLUSIÓN: y.'
    result = verify_postmortem({"root_cause": root_cause}, QUEUE_LOG, "es")
    assert result["_verification"]["removed"]["root_cause_evidence"] == [
        "2026-09-22 10:07:30 ERROR [invoice-worker] mail provider down"]
    assert "[invoice-worker]" not in result["root_cause"]


def test_bracketed_tags_are_not_quotes():
    root_cause = "EVIDENCIA: los avisos de [invoice-worker] y [queue] coinciden con el despliegue. CONCLUSIÓN: y."
    result = verify_postmortem({"root_cause": root_cause}, QUEUE_LOG, "es")
    assert result["_verification"]["removed_count"] == 0
    assert result["root_cause"] == root_cause


def test_json_array_of_quotes_in_evidence():
    root_cause = (
        'EVIDENCIA: ["2026-09-22 10:05:00 WARN  [alert] InvoiceEmailQueueAgeHigh oldest_age_s=292 threshold_s=180", '
        '"2026-09-22 10:05:00 WARN  [alert] DiskFull"]. CONCLUSIÓN: y.'
    )
    result = verify_postmortem({"root_cause": root_cause}, QUEUE_LOG, "es")
    assert result["_verification"]["removed"]["root_cause_evidence"] == ["2026-09-22 10:05:00 WARN  [alert] DiskFull"]


def test_plain_log_lines_separated_by_semicolons_are_checked_one_by_one():
    real = ("2026-09-22 10:08:21 INFO  [ops] config diff found: WORKER_CONCURRENCY changed from 8 to 1 during rollout; "
            "2026-09-22 10:09:00 INFO  [deploy] restored WORKER_CONCURRENCY=8 on all four replicas")
    kept = verify_postmortem({"root_cause": f"EVIDENCIA: {real}. CONCLUSIÓN: y."}, QUEUE_LOG, "es")
    assert kept["_verification"]["removed_count"] == 0
    mixed = verify_postmortem(
        {"root_cause": f"EVIDENCIA: {real}; 2026-09-22 10:09:30 ERROR [db] pool exhausted. CONCLUSIÓN: y."},
        QUEUE_LOG, "es")
    assert mixed["_verification"]["removed"]["root_cause_evidence"] == ["2026-09-22 10:09:30 ERROR [db] pool exhausted"]


# --- Timeline -------------------------------------------------------------------------

def test_timeline_entries_with_invented_clock_times_are_removed():
    result = _verify({"timeline": [
        {"time": "10:05", "event": "backlog"},
        {"time": "10:10:05", "event": "503"},
        {"time": "08:15", "event": "deploy"},
        {"time": "T+00:03", "event": "relative"},
        {"time": "inicio", "event": "no clock time"},
        {"event": "no time at all"},
    ]})
    assert [e["event"] for e in result["timeline"]] == ["backlog", "503", "relative", "no clock time", "no time at all"]
    assert result["_verification"]["removed"]["timeline"] == [{"time": "08:15", "event": "deploy"}]


def test_single_digit_hour_matches_the_log():
    result = verify_postmortem({"timeline": [{"time": "9:05", "event": "x"}]}, "09:05:12 ERROR x", "es")
    assert result["_verification"]["removed_count"] == 0


# --- Actions taken --------------------------------------------------------------------

def test_actions_with_versions_or_times_not_in_the_log_are_removed():
    result = _verify({"actions_taken": [
        "Rollback a v2.4.0",
        "Rollback a la versión 2.3.0",
        "Reinicio a las 14:30",
        "Se activó el modo de mantenimiento",
    ]})
    assert result["actions_taken"] == ["Rollback a v2.4.0", "Se activó el modo de mantenimiento"]
    assert result["_verification"]["removed"]["actions_taken"] == ["Rollback a la versión 2.3.0", "Reinicio a las 14:30"]


@pytest.mark.parametrize("language", ["es", "en"])
def test_no_actions_left_uses_the_fixed_phrase(language):
    result = _verify({"actions_taken": ["Rollback to 2.3.0"]}, language=language)
    assert result["actions_taken"] == [TEXT[language]["no_actions"]]


def test_empty_actions_stay_empty():
    assert _verify({"actions_taken": []})["actions_taken"] == []


# --- Mentions and confidence ----------------------------------------------------------

def test_versions_and_times_in_prose_are_reported_not_removed():
    summary = "Tras el despliegue 2.3.1 a las 08:15 fallaron los pagos (v2.4.0 a las 10:05)."
    result = _verify({"summary": summary, "title": "Pagos 08:15"})
    assert result["summary"] == summary
    assert result["_verification"]["unverified_mentions"] == ["08:15", "2.3.1"]
    assert result["_verification"]["removed_count"] == 0


@pytest.mark.parametrize("confidence,expected,capped_from", [
    ("85%", f"{CONFIDENCE_CAP}%", "85%"),
    ("40%", "40%", None),
    ("alta", "alta", None),
    (None, None, None),
])
def test_confidence_is_capped_only_when_something_was_removed(confidence, expected, capped_from):
    postmortem = {
        "evidence_lines": ["2026-01-01 10:05:00 WARN [queue] backlog 12000 messages", "invented line here"],
        "confidence_level": confidence,
    }
    result = _verify(postmortem)
    assert result["confidence_level"] == expected
    assert result["_verification"]["confidence_capped_from"] == capped_from


def test_nothing_removed_keeps_confidence():
    result = _verify({"evidence_lines": ["payment provider returned 503"], "confidence_level": "95%"})
    assert result["confidence_level"] == "95%"


def test_non_dict_answers_pass_through():
    assert verify_postmortem(["not", "a", "dict"], LOG) == ["not", "a", "dict"]


# --- Route ----------------------------------------------------------------------------

@pytest.mark.parametrize("stream", [False, True])
def test_analyze_route_returns_and_stores_the_checked_answer(tmp_path, monkeypatch, stream):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("DEMO_MODE", "false")
    for name in [m for m in sys.modules if m in ("config", "app") or m.startswith(("models", "routes", "services"))]:
        del sys.modules[name]
    app_module = importlib.import_module("app")
    app_module.limiter.enabled = False
    import routes.analyze as analyze_route

    answer = {
        "title": "Pagos caídos", "severity": "P1", "summary": "s", "confidence_level": "90%",
        "evidence_lines": ["2026-01-01 10:10:05 ERROR [api] payment provider returned 503 for all requests",
                           "2026-01-01 10:07:00 ERROR [db] connection pool exhausted"],
        "timeline": [{"time": "10:10", "event": "503"}, {"time": "08:15", "event": "deploy"}],
    }
    monkeypatch.setattr(analyze_route, "analyze_logs", lambda content, language="es": json.loads(json.dumps(answer)))
    monkeypatch.setattr(analyze_route, "analyze_logs_stream", lambda content, language="es": iter(
        [json.dumps({"status": "complete", "postmortem": json.loads(json.dumps(answer))})]))
    client = app_module.app.test_client()

    resp = client.post("/api/analyze", json={"content": LOG + "\n" + LOG, "stream": stream},
                       headers={"X-Client-Id": "alice-0000000000000000"})
    body = resp.get_data(as_text=True)
    payload = json.loads(body.split("data: ", 1)[1]) if stream else json.loads(body)

    assert resp.status_code == 200
    postmortem = payload["postmortem"]
    assert postmortem["_verification"]["removed_count"] == 2
    assert len(postmortem["evidence_lines"]) == 1
    assert [e["time"] for e in postmortem["timeline"]] == ["10:10"]
    assert postmortem["confidence_level"] == f"{CONFIDENCE_CAP}%"

    stored = client.get(f"/api/postmortems/{payload['id']}", headers={"X-Client-Id": "alice-0000000000000000"})
    assert stored.get_json()["data"]["_verification"]["removed_count"] == 2


def test_quotes_without_brackets_or_with_fields_reordered_are_kept():
    """Regression seen live: the model wrote "INFO ops" for "INFO  [ops]" and summarised a queue line
    with its fields reordered. All of it was real, yet it was removed and confidence fell to 50%."""
    root_cause = (
        "TRIGGER INICIAL: x. EVIDENCIA: "
        "[2026-09-22 10:08:21 INFO ops config diff found: WORKER_CONCURRENCY changed from 8 to 1 during rollout]; "
        "[2026-09-22 10:07:01 ERROR invoice-worker delivery SLA exceeded for synthetic order fixture-001 "
        "elapsed_s=360 sla_s=300]; [2026-09-22 10:01:00 WARN queue depth=118 processed_per_min=16]. CONCLUSIÓN: y."
    )
    result = verify_postmortem({"root_cause": root_cause, "confidence_level": "92%"}, QUEUE_LOG, "es")
    assert result["_verification"]["removed_count"] == 0
    assert result["confidence_level"] == "92%"


def test_summary_of_a_real_line_with_a_changed_number_is_removed():
    root_cause = "EVIDENCIA: [2026-09-22 10:01:00 WARN queue depth=999 processed_per_min=16]. CONCLUSIÓN: y."
    result = verify_postmortem({"root_cause": root_cause}, QUEUE_LOG, "es")
    assert result["_verification"]["removed_count"] == 1


# --- Impact figures ---------------------------------------------------------------------

@pytest.mark.parametrize("figure,log", [
    ("4,812", "SSL handshake failed for 4,812 clients in last 60s"),
    ("4812 clients", "SSL handshake failed for 4,812 clients in last 60s"),
    ("4.812 clientes", "SSL handshake failed for 4,812 clients in last 60s"),
    ("2 usuarios (dos solicitudes POST /api/checkout fallidas)", "user 1 failed\nuser 2 failed"),
    ("0 (solo un pedido sintético)", "order fixture-001 created"),
    ("1 synthetic order (fixture-001)", "order fixture-001 created"),
    ("214 + 1,284 pedidos perdidos (total 1,498)", "214 users pending\n1,284 orders lost"),
    ("Not identified", "anything"),
    ("users between 10:05 and 10:20", "10:05 ERROR x\n10:20 INFO recovered"),
])
def test_impact_figures_found_in_the_log_are_not_reported(figure, log):
    result = verify_postmortem({"impact": {"users_affected": figure}}, log, "en")
    assert result["_verification"]["unverified_mentions"] == []


@pytest.mark.parametrize("figure,log,reported", [
    # Seen live: 37% and 60s are in the log, "~80 requests per minute" and 30 users are not.
    ("Approximately 30 users (37% of ~80 requests per minute during the 60-second window)",
     "checkout failure rate 37% over last 60s", ["30", "80"]),
    # Captured answer to a free-text description: the count of 45 was invented.
    ("aproximadamente 45 usuarios (conteo de tickets en logs)",
     "Since this morning's deploy the invoice emails arrive hours late", ["45"]),
    ("$12,000 in lost orders", "1,284 orders lost", ["12,000"]),
    ("users between 10:05 and 10:30", "10:05 ERROR x", ["10:30"]),
])
def test_impact_figures_not_in_the_log_are_reported(figure, log, reported):
    result = verify_postmortem({"impact": {"users_affected": figure}}, log, "en")
    assert result["_verification"]["unverified_mentions"] == reported


def test_impact_figures_are_reported_not_removed():
    impact = {"users_affected": "about 45 users", "revenue_impact": "$900", "duration": "3 minutes"}
    result = verify_postmortem({"impact": dict(impact), "confidence_level": "80%"}, "deploy failed", "en")
    assert result["impact"] == impact
    assert result["confidence_level"] == "80%"
    assert result["_verification"]["removed_count"] == 0
    assert result["_verification"]["unverified_mentions"] == ["45", "900"]


def test_missing_or_odd_impact_is_ignored():
    for impact in (None, "n/a", {"users_affected": None}, {"users_affected": 12}):
        result = verify_postmortem({"impact": impact}, "12 users failed", "en")
        assert result["_verification"]["unverified_mentions"] == []
