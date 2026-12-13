import importlib
import json
import sys
from datetime import datetime

import pytest
from flask import Flask

from services.export_labels import value_or_no_data
from services.markdown_generator import generate_markdown
from services.pdf_generator import generate_pdf

POSTMORTEM = {
    "title": "Fallo de checkout",
    "severity": "P3",
    "summary": "Resumen.",
    "timeline": [{"time": "03:10:13", "event": "Lock lento", "type": "warning"}],
    "root_cause": "CONCLUSIÓN: falta circuit breaker.",
    "impact": {"users_affected": 1, "duration": "2 segundos",
               "services_affected": ["api-gateway"], "revenue_impact": "Unknown"},
    "actions_taken": [],
    "action_items": [{"description": "Agregar circuit breaker", "priority": "HIGH", "owner": "TBD"}],
    "lessons_learned": [],
    "monitoring_recommendations": [],
}


def test_value_or_no_data_hides_missing_markers():
    assert value_or_no_data("Unknown") == "Sin datos"
    assert value_or_no_data("desconocido") == "Sin datos"
    assert value_or_no_data(None) == "Sin datos"
    assert value_or_no_data([]) == "Sin datos"
    assert value_or_no_data(["a", "b"]) == "a, b"
    assert value_or_no_data(0) == "0"


def test_markdown_is_in_spanish_without_old_domain():
    md = generate_markdown(POSTMORTEM)
    for heading in ("Resumen ejecutivo", "Análisis de causa raíz", "Impacto", "Tareas de seguimiento"):
        assert f"{heading}" in md
    for english in ("Executive Summary", "Root Cause", "Action Items", "Unknown", "Owner", "TBD"):
        assert english not in md
    assert "cubepath" not in md
    assert "**Impacto económico:** Sin datos" in md
    for label in ("Baja", "Aviso", "ALTA"):
        assert label in md
    assert "Responsable: por asignar" in md


@pytest.fixture
def sqlite_export_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr("dotenv.load_dotenv", lambda: False)

    # The model selects its database on import and the routes bind its functions.
    # Reload the parent packages too, so their cached attributes stay isolated.
    module_names = ("config", "models", "models.postmortem", "routes", "routes.export", "routes.history")
    previous_modules = {name: sys.modules.pop(name) for name in module_names if name in sys.modules}
    try:
        from models import postmortem
        from routes import export, history

        yield postmortem, export, history
    finally:
        for name in module_names:
            sys.modules.pop(name, None)
        sys.modules.update(previous_modules)


@pytest.mark.parametrize(
    ("timezone_field", "expected"),
    [
        ({"timezone": "America/Toronto"}, "2026-07-03 21:30 (UTC-04:00)"),
        ({"timezone": "Asia/Kathmandu"}, "2026-07-04 07:15 (UTC+05:45)"),
        ({}, "2026-07-04 01:30 (UTC+00:00)"),
        ({"timezone": "Invalid/Zone"}, "2026-07-04 01:30 UTC"),
    ],
)
def test_markdown_export_uses_stored_creation_time(sqlite_export_routes, monkeypatch, timezone_field, expected):
    _, export, _ = sqlite_export_routes
    records = {"stored-id": {"created_at": "2026-07-04T01:30:00Z"}}
    monkeypatch.setattr(export, "get_postmortem_by_id", records.get)
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/markdown", json={
        "postmortem": {**POSTMORTEM, "id": "stored-id"},
        **timezone_field,
    })

    assert response.status_code == 200
    assert response.mimetype == "text/markdown"
    assert f"**Generado:** {expected}  " in response.get_data(as_text=True)


def test_markdown_export_uses_id_from_saved_history_result(sqlite_export_routes, monkeypatch):
    from services import export_time

    postmortem, export, history = sqlite_export_routes

    class SavedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 7, 4, 1, 30, tzinfo=tz)

    class ExportDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 7, 5, 12, 0, tzinfo=tz)

    monkeypatch.setattr(postmortem, "datetime", SavedDatetime)
    monkeypatch.setattr(export_time, "datetime", ExportDatetime)
    postmortem.init_db()
    record_id = postmortem.save_postmortem(POSTMORTEM)

    app = Flask(__name__)
    app.register_blueprint(history.history_bp)
    app.register_blueprint(export.export_bp)
    client = app.test_client()

    history_response = client.get(f"/api/postmortems/{record_id}")
    assert history_response.status_code == 200
    saved = history_response.get_json()
    assert saved["id"] == record_id
    assert saved["data"] == POSTMORTEM

    response = client.post("/api/export/markdown", json={
        "postmortem": saved["data"],
        "postmortem_id": saved["id"],
        "timezone": "America/Toronto",
    })

    assert response.status_code == 200
    assert "**Generado:** 2026-07-03 21:30 (UTC-04:00)  " in response.get_data(as_text=True)


def test_markdown_export_without_stored_time_uses_local_export_time(sqlite_export_routes, monkeypatch):
    from services import export_time

    _, export, _ = sqlite_export_routes

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 15, 3, 30, tzinfo=tz)

    monkeypatch.setattr(export_time, "datetime", FrozenDatetime)
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/markdown", json={
        "postmortem": POSTMORTEM,
        "timezone": "America/Toronto",
    })

    assert response.status_code == 200
    assert "**Generado:** 2026-01-14 22:30 (UTC-05:00)  " in response.get_data(as_text=True)


def test_pdf_still_builds():
    assert generate_pdf(POSTMORTEM).startswith(b"%PDF")


def test_markdown_in_english_when_postmortem_is_english():
    md = generate_markdown({**POSTMORTEM, "language": "en"})
    for heading in ("Executive summary", "Root cause analysis", "Impact", "Follow-up tasks", "Lessons learned"):
        assert heading in md
    for spanish in ("Resumen ejecutivo", "Responsable", "Sin datos", "Generado"):
        assert spanish not in md
    assert "**Revenue impact:** No data" in md
    assert "Owner: unassigned" in md
    for label in ("HIGH", "Warning"):
        assert label in md


def test_pdf_builds_in_english():
    assert generate_pdf({**POSTMORTEM, "language": "en"}).startswith(b"%PDF")


def test_system_prompt_language_rule():
    from prompts.analyze import build_system_prompt
    es, en = build_system_prompt("es"), build_system_prompt("en")
    assert "MUST be written in Spanish" in es
    assert "__LANGUAGE_RULE__" not in es
    assert "MUST be written in English" in en
    assert "TRIGGER, CASCADE, EVIDENCE, CONCLUSION" in en
    assert build_system_prompt("fr") == es


def test_local_postmortem_follows_language():
    from services.local_filtering import process_with_local_filter
    pm, should_call_llm, _, _ = process_with_local_filter("[INFO] Server started OK\n[DEBUG] Ready", "en")
    assert not should_call_llm
    assert pm["language"] == "en"
    assert pm["title"].startswith("Routine Event")


def test_english_postmortem_gets_english_fixed_phrases():
    from services.export_labels import localize_fixed_phrases
    pm = localize_fixed_phrases({
        "language": "en",
        "root_cause": "TRIGGER INICIAL: deploy. CASCADA: A → B. EVIDENCIA: [x] sin respuesta. CONCLUSIÓN: no timeout.",
        "security_assessment": {"detected": "no", "details": "Sin indicios de ataque"},
        "context": {"origin": "No identificado"},
        "evidence_lines": ["No identificado"],
    })
    assert pm["root_cause"] == "TRIGGER: deploy. CASCADE: A → B. EVIDENCE: [x] sin respuesta. CONCLUSION: no timeout."
    assert pm["security_assessment"]["details"] == "No signs of attack"
    assert pm["context"]["origin"] == "Not identified"
    assert pm["evidence_lines"] == ["No identificado"]  # log quotes stay as they are
    spanish = {"root_cause": "TRIGGER INICIAL: x", "language": "es"}
    assert localize_fixed_phrases(spanish) == spanish


@pytest.mark.parametrize("spanish,english", [
    ("8 minutos 0 segundos", "8 minutes 0 seconds"),
    ("1 minuto 10 segundos", "1 minute 10 seconds"),
    ("2 segundos", "2 seconds"),
    ("1 hora y 5 minutos", "1 hour and 5 minutes"),
    ("aproximadamente 3 horas", "about 3 hours"),
    ("menos de 1 minuto", "less than 1 minute"),
    ("45 Minutos", "45 minutes"),
    ("2 días", "2 days"),
    ("18 minutes 40 seconds", "18 minutes 40 seconds"),
    ("< 1 min", "< 1 min"),
    ("No identificado", "Not identified"),
])
def test_english_postmortem_gets_an_english_duration(spanish, english):
    from services.export_labels import localize_fixed_phrases
    pm = localize_fixed_phrases({"language": "en", "impact": {"duration": spanish, "users_affected": "12"}})
    assert pm["impact"] == {"duration": english, "users_affected": "12"}


def test_duration_is_only_translated_in_english_and_only_in_the_duration_field():
    from services.export_labels import localize_fixed_phrases
    spanish = {"language": "es", "impact": {"duration": "8 minutos 0 segundos"}}
    assert localize_fixed_phrases(spanish) == spanish
    english = localize_fixed_phrases({
        "language": "en",
        "impact": {"duration": "3 minutos", "users_affected": "retries for 3 minutos"},
        "evidence_lines": ["worker paused 3 minutos"],
    })
    assert english["impact"]["users_affected"] == "retries for 3 minutos"
    assert english["evidence_lines"] == ["worker paused 3 minutos"]


def test_postmortem_without_impact_is_left_alone():
    from services.export_labels import localize_fixed_phrases
    assert localize_fixed_phrases({"language": "en", "impact": None}) == {"language": "en", "impact": None}


@pytest.mark.parametrize("stream", [False, True])
def test_analyze_route_returns_and_stores_an_english_duration(tmp_path, monkeypatch, stream):
    """Seen live: an English postmortem showed "8 minutos 0 segundos" as its duration."""
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("DEMO_MODE", "false")
    for name in [m for m in sys.modules if m in ("config", "app") or m.startswith(("models", "routes", "services"))]:
        del sys.modules[name]
    app_module = importlib.import_module("app")
    app_module.limiter.enabled = False
    import routes.analyze as analyze_route

    answer = {"title": "Checkout errors", "severity": "P1", "summary": "s",
              "impact": {"duration": "8 minutos 0 segundos", "users_affected": "Not identified"}}
    monkeypatch.setattr(analyze_route, "analyze_logs", lambda content, language="es": json.loads(json.dumps(answer)))
    monkeypatch.setattr(analyze_route, "analyze_logs_stream", lambda content, language="es": iter(
        [json.dumps({"status": "complete", "postmortem": json.loads(json.dumps(answer))})]))
    client = app_module.app.test_client()
    log = "2026-11-20 14:06:10 ERROR [checkout] payment authorization failed\n" * 2
    headers = {"X-Client-Id": "bob-00000000000000000"}

    resp = client.post("/api/analyze", json={"content": log, "stream": stream, "language": "en"}, headers=headers)
    body = resp.get_data(as_text=True)
    payload = json.loads(body.split("data: ", 1)[1]) if stream else json.loads(body)

    assert resp.status_code == 200
    assert payload["postmortem"]["impact"]["duration"] == "8 minutes 0 seconds"
    stored = client.get(f"/api/postmortems/{payload['id']}", headers=headers).get_json()
    assert stored["data"]["impact"]["duration"] == "8 minutes 0 seconds"


def test_pdf_replaces_glyphs_the_font_lacks():
    from services.pdf_generator import _pdf_safe
    assert _pdf_safe({"a": ["5‑second"]}) == {"a": ["5-second"]}


def test_pdf_embeds_brand_fonts():
    from services import pdf_generator
    assert pdf_generator.FONTS["body"] == "Geist-Regular"
    pdf = generate_pdf({**POSTMORTEM, "root_cause": "CASCADA: A → B"})
    for font in (b"Geist-Regular", b"Archivo-SemiExpanded-SemiBold", b"GeistMono-Regular"):
        assert font in pdf


def test_pdf_fonts_fall_back_when_files_are_missing(tmp_path, monkeypatch):
    from services import pdf_generator
    # Simula un proceso nuevo: ninguna fuente registrada y la carpeta vacía.
    monkeypatch.setattr(pdf_generator.pdfmetrics, "getRegisteredFontNames", lambda: [])
    fonts = pdf_generator._register_fonts(tmp_path)
    assert fonts["body"] == "Helvetica"
    assert fonts["mono"] == "Courier"



def test_pdf_footer_is_brand_and_link_only():
    from services.export_labels import LABELS
    from services.pdf_generator import footer_text
    assert footer_text(LABELS["es"]) == "Generado con <b>Postmortem.ai</b> (https://github.com/LMerikov/postmortem-ai)."
    assert footer_text(LABELS["en"]) == "Generated with <b>Postmortem.ai</b> (https://github.com/LMerikov/postmortem-ai)."


def test_pdf_palette_matches_the_app():
    from services.pdf_generator import PRIORITY_HEX, SEVERITY_HEX, block_text_hex
    # frontend/src/components/Postmortem/SeverityBadge.jsx y ActionItems.jsx
    assert SEVERITY_HEX == {"P0": "D9261C", "P1": "F0C20A", "P2": "2B57D6", "P3": "F2F2EC", "P4": "8C8C88"}
    assert PRIORITY_HEX == {"HIGH": "D9261C", "MEDIUM": "F0C20A", "LOW": "8C8C88"}
    assert [block_text_hex(SEVERITY_HEX[s]) for s in ("P0", "P1", "P2", "P3", "P4")] == \
        ["FFFFFF", "111111", "FFFFFF", "111111", "111111"]


def test_pdf_builds_for_every_severity():
    for severity in ("P0", "P1", "P2", "P3", "P4", "P9"):
        assert generate_pdf({**POSTMORTEM, "severity": severity}).startswith(b"%PDF")


def test_markdown_icons_follow_the_app_palette():
    from services.markdown_generator import PRIORITY_ICONS, SEVERITY_ICONS
    assert SEVERITY_ICONS == {"P0": "🔴", "P1": "🟡", "P2": "🔵", "P3": "⚪", "P4": "⚫"}
    assert PRIORITY_ICONS == {"HIGH": "🔴", "MEDIUM": "🟡", "LOW": "⚫"}
    md = generate_markdown({**POSTMORTEM, "severity": "P1", "language": "en"})
    assert "**Severity:** 🟡 P1 - High" in md
    assert "[🔴 HIGH]" in md


# --- Hora de creación: desfase del navegador primero, luego nombre de zona, luego UTC ---

CREATED = "2026-07-04T01:30:00Z"


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"utc_offset": -240}, "2026-07-03 21:30 (UTC-04:00)"),
        ({"utc_offset": 345}, "2026-07-04 07:15 (UTC+05:45)"),
        ({"utc_offset": 840}, "2026-07-04 15:30 (UTC+14:00)"),
        ({"utc_offset": -720}, "2026-07-03 13:30 (UTC-12:00)"),
        ({"utc_offset": 0, "timezone_name": "Asia/Tokyo"}, "2026-07-04 01:30 (UTC+00:00)"),
        # El desfase manda sobre el nombre de zona.
        ({"utc_offset": -180, "timezone_name": "America/Toronto"}, "2026-07-03 22:30 (UTC-03:00)"),
    ],
)
def test_browser_offset_comes_first(kwargs, expected):
    from services.export_time import format_created_at

    assert format_created_at(CREATED, **kwargs) == expected


@pytest.mark.parametrize("bad_offset", [841, -841, 99999, True, False, "-240", -240.5, None, [], {}])
def test_invalid_offsets_fall_back_to_the_zone_name(bad_offset):
    from services.export_time import format_created_at

    assert format_created_at(CREATED, "America/Toronto", bad_offset) == "2026-07-03 21:30 (UTC-04:00)"


@pytest.mark.parametrize("bad_zone", ["Invalid/Zone", "", None, 123, "x" * 65, "../../etc/passwd", "America/"])
def test_invalid_offset_and_zone_fall_back_to_utc(bad_zone):
    from services.export_time import format_created_at

    assert format_created_at(CREATED, bad_zone, "nope") == "2026-07-04 01:30 UTC"


@pytest.mark.parametrize(
    ("created_at", "expected"),
    [
        ("2026-07-04T01:30:00", "2026-07-03 21:30 (UTC-04:00)"),  # sin zona: se toma como UTC
        ("2026-07-04T03:30:00+02:00", "2026-07-03 21:30 (UTC-04:00)"),
    ],
)
def test_stored_times_are_read_as_utc_instants(created_at, expected):
    from services.export_time import format_created_at

    assert format_created_at(created_at, utc_offset=-240) == expected


@pytest.mark.parametrize(
    ("zone", "offset", "expected"),
    [
        # Zonas que tzdata 2024.2 no conocía o calculaba mal; el navegador manda el desfase real.
        ("America/Coyhaique", -180, "2026-12-06 09:00 (UTC-03:00)"),
        ("America/Asuncion", -180, "2026-12-06 09:00 (UTC-03:00)"),
        ("America/Santiago", -180, "2026-12-06 09:00 (UTC-03:00)"),
        ("Asia/Kolkata", 330, "2026-12-06 17:30 (UTC+05:30)"),
        ("Australia/Lord_Howe", 660, "2026-12-06 23:00 (UTC+11:00)"),
    ],
)
def test_offset_and_zone_name_agree_with_current_tzdata(zone, offset, expected):
    from services.export_time import format_created_at

    created = "2026-12-06T12:00:00Z"
    assert format_created_at(created, zone, offset) == expected
    assert format_created_at(created, zone) == expected


def _spy_on_time(monkeypatch, module):
    calls = []
    real = module.format_created_at

    def spy(*args):
        calls.append(args)
        return real(*args)

    monkeypatch.setattr(module, "format_created_at", spy)
    return calls


def test_markdown_export_uses_browser_offset(sqlite_export_routes, monkeypatch):
    _, export, _ = sqlite_export_routes
    monkeypatch.setattr(export, "get_postmortem_by_id", {"stored-id": {"created_at": CREATED}}.get)
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/markdown", json={
        "postmortem": POSTMORTEM,
        "postmortem_id": "stored-id",
        "timezone": "America/Coyhaique",
        "utc_offset": -180,
    })

    assert response.status_code == 200
    assert "**Generado:** 2026-07-03 22:30 (UTC-03:00)  " in response.get_data(as_text=True)


def test_pdf_export_uses_stored_time_and_browser_offset(sqlite_export_routes, monkeypatch):
    from services import pdf_generator

    _, export, _ = sqlite_export_routes
    monkeypatch.setattr(export, "get_postmortem_by_id", {"stored-id": {"created_at": CREATED}}.get)
    calls = _spy_on_time(monkeypatch, pdf_generator)
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/pdf", json={
        "postmortem": POSTMORTEM,
        "postmortem_id": "stored-id",
        "timezone": "Asia/Kolkata",
        "utc_offset": 330,
    })

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert calls == [(CREATED, "Asia/Kolkata", 330)]


def test_pdf_and_markdown_show_the_same_time(sqlite_export_routes, monkeypatch):
    from services import markdown_generator, pdf_generator

    _, export, _ = sqlite_export_routes
    monkeypatch.setattr(export, "get_postmortem_by_id", {"stored-id": {"created_at": CREATED}}.get)
    pdf_calls = _spy_on_time(monkeypatch, pdf_generator)
    md_calls = _spy_on_time(monkeypatch, markdown_generator)
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)
    client = app.test_client()
    body = {"postmortem": POSTMORTEM, "postmortem_id": "stored-id", "timezone": "Europe/Madrid", "utc_offset": 120}

    assert client.post("/api/export/pdf", json=body).status_code == 200
    assert client.post("/api/export/markdown", json=body).status_code == 200
    assert pdf_calls == md_calls == [(CREATED, "Europe/Madrid", 120)]


@pytest.mark.parametrize("bad_id", [123, ["stored-id"], {"id": "stored-id"}, None])
def test_non_string_ids_are_not_looked_up(sqlite_export_routes, monkeypatch, bad_id):
    _, export, _ = sqlite_export_routes
    looked_up = []
    monkeypatch.setattr(export, "get_postmortem_by_id", lambda pid: looked_up.append(pid))
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/markdown", json={"postmortem": POSTMORTEM, "postmortem_id": bad_id})

    assert response.status_code == 200
    assert looked_up == []


def test_title_as_number_returns_400(sqlite_export_routes):
    _, export, _ = sqlite_export_routes
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/markdown", json={
        "postmortem": {**POSTMORTEM, "title": 123},
    })
    assert response.status_code == 400
    assert "title must be a string" in response.get_json()["error"]


def test_summary_as_list_returns_400(sqlite_export_routes):
    _, export, _ = sqlite_export_routes
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/markdown", json={
        "postmortem": {**POSTMORTEM, "summary": ["a", "b", "c"]},
    })
    assert response.status_code == 400
    assert "summary must be a string" in response.get_json()["error"]


def test_root_cause_as_number_returns_400(sqlite_export_routes):
    _, export, _ = sqlite_export_routes
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/pdf", json={
        "postmortem": {**POSTMORTEM, "root_cause": 456},
    })
    assert response.status_code == 400
    assert "root_cause must be a string" in response.get_json()["error"]


def test_security_assessment_as_number_returns_400(sqlite_export_routes):
    _, export, _ = sqlite_export_routes
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/pdf", json={
        "postmortem": {**POSTMORTEM, "security_assessment": 789},
    })
    assert response.status_code == 400
    assert "security_assessment must be an object" in response.get_json()["error"]


def test_security_assessment_as_list_returns_400(sqlite_export_routes):
    _, export, _ = sqlite_export_routes
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/pdf", json={
        "postmortem": {**POSTMORTEM, "security_assessment": ["detected", "no"]},
    })
    assert response.status_code == 400
    assert "security_assessment must be an object" in response.get_json()["error"]


@pytest.mark.parametrize("field", ["title", "summary", "root_cause", "security_assessment"])
def test_missing_optional_fields_still_export(sqlite_export_routes, field):
    """The exporter must not start rejecting records that simply omit a field."""
    _, export, _ = sqlite_export_routes
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    postmortem = {k: v for k, v in POSTMORTEM.items() if k != field}
    response = app.test_client().post("/api/export/markdown", json={"postmortem": postmortem})

    assert response.status_code == 200


def test_dict_security_assessment_still_exports(sqlite_export_routes):
    _, export, _ = sqlite_export_routes
    app = Flask(__name__)
    app.register_blueprint(export.export_bp)

    response = app.test_client().post("/api/export/pdf", json={
        "postmortem": {**POSTMORTEM, "security_assessment": {"detected": "no", "details": "Sin indicios"}},
    })

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"

