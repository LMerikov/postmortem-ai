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
