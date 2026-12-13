import json

import pytest
from flask import Flask

from services import llm_service
from services.markdown_generator import generate_markdown
from services.pdf_generator import generate_pdf
from services.postmortem_shape import missing_required_fields, normalize_postmortem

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


def test_missing_required_fields_flags_empty_postmortems():
    complete = {"title": "ok", "timeline": [{"event": "boom"}], "action_items": [{"description": "fix"}]}
    assert missing_required_fields(normalize_postmortem(complete)) == []
    assert missing_required_fields(normalize_postmortem({})) == ["title", "timeline", "action_items"]
    assert missing_required_fields(normalize_postmortem({"title": "ok"})) == ["timeline", "action_items"]
    assert missing_required_fields(None) == ["title", "timeline", "action_items"]
    assert missing_required_fields("texto") == ["title", "timeline", "action_items"]


def test_missing_required_fields_allows_empty_timeline_with_action_items():
    """Maintainer case: a vague description-only incident has 3 action items
    but an empty timeline; it must not be rejected. The symmetric case
    (timeline only) is equally valid. Title is still required."""
    vague = {
        "title": "Vague incident",
        "timeline": [],
        "action_items": [
            {"description": "clarify impact"},
            {"description": "assign owner"},
            {"description": "follow up"},
        ],
    }
    assert missing_required_fields(normalize_postmortem(vague)) == []

    timeline_only = {"title": "ok", "timeline": [{"event": "boom"}], "action_items": []}
    assert missing_required_fields(normalize_postmortem(timeline_only)) == []

    assert missing_required_fields(normalize_postmortem(
        {"title": "ok", "timeline": [], "action_items": []})) == ["timeline", "action_items"]
    assert missing_required_fields(normalize_postmortem(
        {"title": "  ", "timeline": [{"event": "boom"}], "action_items": [{"description": "fix"}]})) == ["title"]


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
