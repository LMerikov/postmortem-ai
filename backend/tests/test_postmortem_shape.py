import json
from pathlib import Path

import pytest
from flask import Flask

from services import llm_service
from services.markdown_generator import generate_markdown
from services.pdf_generator import generate_pdf
from services.postmortem_shape import normalize_postmortem

# Forma real devuelta por Groq con examples/logs/01-db-pool-exhausted.log: el primer
# elemento es un objeto y los siguientes son objetos codificados como texto JSON.
MALFORMED = {
    "title": "Pool de conexiones agotado",
    "severity": "P1",
    "timeline": [
        {"time": "03:00:01", "event": "Arranca el job", "type": "info"},
        '{"time": "03:04:10", "event": "Pool agotado", "type": "error"}',
        "03:06 se reinicia orders-api",
    ],
    "action_items": [
        {"description": "Cerrar transacciones en el job", "owner": "Equipo de backend", "priority": "HIGH"},
        '{"priority":"HIGH","description":"Limitar el pool por servicio","owner":"DBA team"}',
        '{"priority":"MEDIUM","description":"Circuit breaker en orders‑api","owner":"Plataforma"}',
    ],
}

WHOLE_MALFORMED = json.loads((Path(__file__).parent / "fixtures/malformed-answer.json").read_text())


def test_whole_answer_is_normalized_without_changing_the_input():
    original = json.loads(json.dumps(WHOLE_MALFORMED))
    result = normalize_postmortem(original)
    assert original == WHOLE_MALFORMED
    assert result["severity"] == "P3"
    assert result["impact"] == {
        "users_affected": 12, "duration": "5 minutes",
        "services_affected": ["orders-api"], "revenue_impact": "",
    }
    assert result["technical_fix"] == {}
    assert result["sre_metrics"] == {}
    assert result["design_issues"] == ["Missing connection limit"]
    assert result["evidence_lines"] == ["ERROR pool exhausted"]
    assert result["lessons_learned"] == ["Check pool limits", "Exercise recovery"]
    assert result["monitoring_recommendations"] == []
    assert result["actions_taken"] == ["Restarted orders-api"]
    assert normalize_postmortem(result) == result


@pytest.mark.parametrize("field", ["impact", "technical_fix", "sre_metrics"])
@pytest.mark.parametrize("value", [None, 3, True, [], "not an object", '{"broken":'])
def test_unusable_object_fields_become_empty_objects(field, value):
    assert normalize_postmortem({field: value})[field] == {}


@pytest.mark.parametrize("field", ["design_issues", "evidence_lines", "lessons_learned",
                                   "monitoring_recommendations", "actions_taken"])
def test_text_lists_keep_only_supplied_nonempty_strings(field):
    assert normalize_postmortem({field: [" exact evidence ", "", "  ", None, {}, 2]})[field] == [" exact evidence "]
    assert normalize_postmortem({field: "one supplied item"})[field] == ["one supplied item"]
    assert normalize_postmortem({field: None})[field] == []


@pytest.mark.parametrize("severity", ["P0", "P1", "P2", "P3", "P4"])
def test_valid_severity_is_preserved(severity):
    assert normalize_postmortem({"severity": severity})["severity"] == severity


@pytest.mark.parametrize("severity", [None, [], {}, True, 1, "P5", "critical"])
def test_invalid_severity_uses_the_existing_p3_fallback(severity):
    assert normalize_postmortem({"severity": severity})["severity"] == "P3"


def test_json_object_fields_and_nested_types_are_repaired():
    result = normalize_postmortem({
        "technical_fix": '{"immediate":"Restart service"}',
        "sre_metrics": {"error_rates": ["invalid"], "latency_percentiles": "p95 < 100ms"},
        "impact": {"users_affected": {"invalid": True}, "duration": [5],
                   "services_affected": ["api", None, {}]},
    })
    assert result["technical_fix"] == {"immediate": "Restart service"}
    assert result["sre_metrics"] == {"error_rates": "", "latency_percentiles": "p95 < 100ms"}
    assert result["impact"] == {"users_affected": "", "duration": "", "services_affected": ["api"]}


def test_both_exports_render_the_whole_malformed_answer():
    assert generate_pdf(WHOLE_MALFORMED).startswith(b"%PDF")
    markdown = generate_markdown(WHOLE_MALFORMED)
    assert "Malformed saved incident" in markdown
    assert "Restarted orders-api" in markdown
    assert "Check pool limits" in markdown
    assert "orders-api" in markdown
    assert "unexpected" not in markdown


def test_json_text_items_become_objects():
    result = normalize_postmortem(MALFORMED)

    assert result["action_items"] == [
        {"description": "Cerrar transacciones en el job", "owner": "Equipo de backend", "priority": "HIGH"},
        {"priority": "HIGH", "description": "Limitar el pool por servicio", "owner": "DBA team"},
        {"priority": "MEDIUM", "description": "Circuit breaker en orders‑api", "owner": "Plataforma"},
    ]
    assert result["timeline"][1] == {"time": "03:04:10", "event": "Pool agotado", "type": "error"}


def test_plain_text_items_fill_the_main_field():
    result = normalize_postmortem({"action_items": ["Revisar alertas"], "timeline": ["03:06 se reinicia orders-api"]})

    assert result["action_items"] == [{"description": "Revisar alertas"}]
    assert result["timeline"] == [{"event": "03:06 se reinicia orders-api"}]


@pytest.mark.parametrize("junk", [None, 42, 1.5, True, [], ["x"], "", "   "])
def test_unusable_items_are_dropped(junk):
    assert normalize_postmortem({"action_items": [junk, {"description": "ok"}]})["action_items"] == [{"description": "ok"}]


@pytest.mark.parametrize("text", ['{"broken": ', "[1, 2]", "{not json}"])
def test_text_that_is_not_a_json_object_is_kept_as_text(text):
    result = normalize_postmortem({"action_items": [text]})

    assert result["action_items"] == [{"description": text.strip()}]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Revisar alertas", [{"description": "Revisar alertas"}]),
        ({"description": "Una sola"}, [{"description": "Una sola"}]),
        (None, []),
        (7, []),
    ],
)
def test_non_list_fields_become_lists(value, expected):
    assert normalize_postmortem({"action_items": value})["action_items"] == expected


def test_other_fields_and_input_are_left_alone():
    original = json.loads(json.dumps(MALFORMED))
    result = normalize_postmortem({**original, "lessons_learned": ["a"]})

    assert original == MALFORMED
    assert result["lessons_learned"] == ["a"]
    assert "timeline" not in normalize_postmortem({"title": "x"})
    assert normalize_postmortem(None) is None
    assert normalize_postmortem("texto") == "texto"


def test_pdf_builds_from_a_malformed_record():
    assert generate_pdf(MALFORMED).startswith(b"%PDF")


def test_markdown_lists_every_action_item_from_a_malformed_record():
    md = generate_markdown(MALFORMED)

    for text in ("Cerrar transacciones en el job", "Limitar el pool por servicio", "Circuit breaker en orders‑api",
                 "Pool agotado", "03:06 se reinicia orders-api"):
        assert text in md
    assert '{"priority"' not in md


def test_analyze_logs_normalizes_the_model_answer(monkeypatch):
    monkeypatch.setattr(llm_service, "_call_llm", lambda system, user: json.dumps(MALFORMED))

    result = llm_service.analyze_logs("ERROR pool exhausted")

    assert all(isinstance(item, dict) for item in result["action_items"])
    assert all(isinstance(entry, dict) for entry in result["timeline"])


def test_streamed_answer_is_normalized(monkeypatch):
    class FakeProvider:
        name = "groq"

        def stream(self, system, user, max_tokens):
            text = json.dumps(MALFORMED)
            yield text[:40]
            yield text[40:]

        def user_char_budget(self, system):
            return None

    monkeypatch.setattr(llm_service.ProviderFactory, "get_primary_provider", classmethod(lambda cls: FakeProvider()))

    events = [json.loads(e) for e in llm_service.analyze_logs_stream("ERROR pool exhausted")]

    final = events[-1]
    assert final["status"] == "complete"
    assert all(isinstance(item, dict) for item in final["postmortem"]["action_items"])


def test_history_serves_old_records_normalized(monkeypatch):
    from routes import history

    record = {"id": "old", "created_at": "2026-07-04T01:30:00Z", "data": MALFORMED}
    monkeypatch.setattr(history, "get_postmortem_by_id", {"old": record}.get)
    app = Flask(__name__)
    app.register_blueprint(history.history_bp)

    response = app.test_client().get("/api/postmortems/old")

    assert response.status_code == 200
    body = response.get_json()
    assert body["id"] == "old"
    assert body["created_at"] == record["created_at"]
    assert all(isinstance(item, dict) for item in body["data"]["action_items"])


def test_pdf_export_route_no_longer_fails(monkeypatch):
    from routes import export

    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/pdf", json={"postmortem": MALFORMED})

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
