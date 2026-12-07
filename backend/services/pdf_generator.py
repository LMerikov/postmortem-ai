import html
import logging
import re
from io import BytesIO
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
)
from reportlab.lib.enums import TA_LEFT, TA_CENTER
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from services.postmortem_shape import normalize_postmortem
from services.export_labels import (
    LABELS, REPO_URL, ROOT_CAUSE_KEYWORDS, event_type_name, is_missing, is_no_action,
    labels_for, localize_fixed_phrases, owner_name, priority_name, value_or_no_data,
)


logger = logging.getLogger(__name__)

# Paleta de la app (DESIGN.md, frontend/tailwind.config.js): los mismos bloques que
# SeverityBadge y ActionItems, con texto negro sobre los bloques claros.
RED    = "D9261C"
YELLOW = "F0C20A"
BLUE   = "2B57D6"
WHITE  = "F2F2EC"
GREY   = "8C8C88"
OCHRE  = "B8860B"   # amarillo legible como texto sobre blanco (estado "sospechoso")
GREEN  = "1E8E3E"

SEVERITY_HEX = {"P0": RED, "P1": YELLOW, "P2": BLUE, "P3": WHITE, "P4": GREY}
SEVERITY_COLORS = {k: colors.HexColor(f"#{v}") for k, v in SEVERITY_HEX.items()}
PRIORITY_HEX = {"HIGH": RED, "MEDIUM": YELLOW, "LOW": GREY}
# Bloques con texto blanco; el resto lleva texto negro, como en la app.
_WHITE_TEXT = {RED, BLUE}


def block_text_hex(block_hex: str) -> str:
    """Color del texto sobre un bloque de la paleta."""
    return "FFFFFF" if block_hex in _WHITE_TEXT else "111111"


BG       = colors.HexColor("#FFFFFF")
CARD_BG  = colors.HexColor("#F4F4EF")
INK      = colors.HexColor("#111111")
ACCENT   = INK
TEXT     = colors.HexColor("#151515")
TEXT_SEC = colors.HexColor("#6B6B66")
BORDER   = colors.HexColor("#DEDED8")

# Tipografía de la app: Archivo en titulares, Geist en el texto y Geist Mono en logs
# (backend/fonts, licencia OFL). Si faltan, se usa Helvetica/Courier.
FONTS_DIR = Path(__file__).resolve().parent.parent / "fonts"
_FONT_FILES = {
    "heading": "Archivo-SemiExpanded-SemiBold",
    "body": "Geist-Regular",
    "bold": "Geist-SemiBold",
    "italic": "Geist-Italic",
    "bold_italic": "Geist-SemiBoldItalic",
    "mono": "GeistMono-Regular",
}
_FALLBACK_FONTS = {
    "heading": "Helvetica-Bold", "body": "Helvetica", "bold": "Helvetica-Bold",
    "italic": "Helvetica-Oblique", "bold_italic": "Helvetica-BoldOblique", "mono": "Courier",
}


def _register_fonts(fonts_dir: Path = FONTS_DIR) -> dict:
    """Registra las fuentes de la marca y devuelve sus nombres, o los de respaldo si fallan."""
    try:
        registered = pdfmetrics.getRegisteredFontNames()
        for name in _FONT_FILES.values():
            if name not in registered:
                pdfmetrics.registerFont(TTFont(name, str(fonts_dir / f"{name}.ttf")))
        # <b> e <i> dentro de los párrafos usan las variantes de Geist.
        pdfmetrics.registerFontFamily(
            _FONT_FILES["body"], normal=_FONT_FILES["body"], bold=_FONT_FILES["bold"],
            italic=_FONT_FILES["italic"], boldItalic=_FONT_FILES["bold_italic"],
        )
        return dict(_FONT_FILES)
    except Exception as e:
        logger.warning("PDF fonts not available, using Helvetica: %s", e)
        return dict(_FALLBACK_FONTS)


FONTS = _register_fonts()


def footer_text(t: dict) -> str:
    """Pie de cada página: marca y enlace, sin el aviso de borrador (lo muestra la app)."""
    return t["pdf_footer"].format(brand=f"<b>Postmortem.ai</b> ({REPO_URL})")

PAGE_WIDTH = A4[0] - 4 * cm  # ~17cm


# Las fuentes no tienen estos caracteres y los dibujarían como ■.
_PDF_CHARS = str.maketrans({
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2212": "-",
    "\u202f": " ", "\u2009": " ", "\u200b": "",
})


def _pdf_safe(value):
    """Copia del postmortem con los caracteres que la fuente no dibuja ya sustituidos."""
    if isinstance(value, str):
        return value.translate(_PDF_CHARS)
    if isinstance(value, list):
        return [_pdf_safe(v) for v in value]
    if isinstance(value, dict):
        return {k: _pdf_safe(v) for k, v in value.items()}
    return value


def _cell(text, style):
    """Convierte texto en Paragraph para word-wrap correcto en tablas."""
    return Paragraph(str(text), style)


def _add_timeline_section(story, timeline, cell_hdr, cell_style, heading_style, t=LABELS["es"]):
    mono_style = ParagraphStyle("CellMono", parent=cell_style, fontName=FONTS["mono"])
    """Agrega la sección de Timeline al PDF."""
    if not timeline:
        return
    story.append(Paragraph(t["timeline"], heading_style))
    col_w = [2.5 * cm, 11 * cm, 3.5 * cm]
    rows = [[
        _cell(t["time"],  cell_hdr),
        _cell(t["event"], cell_hdr),
        _cell(t["type"],  cell_hdr),
    ]]
    for entry in timeline:
        rows.append([
            _cell(html.escape(entry.get("time", "")),                       mono_style),
            _cell(html.escape(entry.get("event", "")),                      cell_style),
            _cell(html.escape(event_type_name(entry.get("type"), t)),          cell_style),
        ])
    t = Table(rows, colWidths=col_w, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND",   (0, 0), (-1, 0),  INK),
        ("ROWBACKGROUNDS",(0, 1),(-1, -1), [CARD_BG, BG]),
        ("GRID",         (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN",       (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING",  (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING",   (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 4),
    ]))
    story.append(t)
    story.append(Spacer(1, 8))


def _add_error_classification_section(story, error_classification, context, heading_style, cell_style, cell_lbl,
                                      t=LABELS["es"]):
    """Agrega clasificación del error y contexto del evento."""
    has_classification = error_classification and (error_classification.get("type") or error_classification.get("name"))
    has_context = context and any(not is_missing(v) for v in context.values())
    if not has_classification and not has_context:
        return

    story.append(Paragraph(t["classification"], heading_style))
    rows = []
    if has_classification:
        rows.append([_cell(t["class_type"], cell_lbl), _cell(html.escape(str(error_classification.get("type", ""))), cell_style)])
        rows.append([_cell(t["class_name"], cell_lbl), _cell(html.escape(str(error_classification.get("name", ""))), cell_style)])
    if has_context:
        for label, key in [(t["endpoint"], "endpoint"), (t["parameters"], "parameters"), (t["origin"], "origin")]:
            val = context.get(key, "")
            if not is_missing(val):
                rows.append([_cell(label, cell_lbl), _cell(html.escape(str(val)), cell_style)])

    if rows:
        t = Table(rows, colWidths=[4.5 * cm, 12.5 * cm])
        t.setStyle(TableStyle([
            ("BACKGROUND",   (0, 0), (0, -1), CARD_BG),
            ("BACKGROUND",   (1, 0), (1, -1), BG),
            ("GRID",         (0, 0), (-1, -1), 0.4, BORDER),
            ("VALIGN",       (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING",  (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING",   (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING",(0, 0), (-1, -1), 5),
        ]))
        story.append(t)
        story.append(Spacer(1, 8))


def _add_evidence_section(story, evidence_lines, body_style, heading_style, t=LABELS["es"]):
    """Agrega la sección de Evidencia Clave del log."""
    if not evidence_lines:
        return
    story.append(Paragraph(t["evidence"], heading_style))
    for line in evidence_lines:
        story.append(Paragraph(
            f"• <font name='{FONTS['mono']}' size='8'>{html.escape(str(line))}</font>",
            body_style
        ))
    story.append(Spacer(1, 4))


def _add_security_and_confidence(story, security_assessment, confidence_level, attack_analysis, heading_style, cell_style, cell_lbl,
                                  t=LABELS["es"]):
    """Agrega evaluación de seguridad, nivel de confianza y análisis de ataque en una sola tabla."""
    if not security_assessment and not confidence_level:
        return

    story.append(Paragraph(t["security"], heading_style))
    rows = []
    detected = "no"
    if security_assessment:
        detected = security_assessment.get("detected", "no")
        color_map = {"yes": RED, "suspicious": OCHRE, "no": GREEN}
        label_map = t["security_state"]
        color_hex = color_map.get(detected, "555555")
        label = label_map.get(detected, detected.upper())
        rows.append([
            _cell(t["status"], cell_lbl),
            Paragraph(f"<font color='#{color_hex}'><b>{label}</b></font>", cell_style)
        ])
        if security_assessment.get("details"):
            rows.append([_cell(t["details"], cell_lbl), _cell(html.escape(str(security_assessment["details"])), cell_style)])

    if attack_analysis and detected in ("yes", "suspicious"):
        attempt_count = str(attack_analysis.get("attempt_count", ""))
        time_window   = str(attack_analysis.get("time_window", ""))
        pattern       = str(attack_analysis.get("pattern", ""))
        if attempt_count:
            rows.append([_cell(t["attempts"], cell_lbl),          _cell(html.escape(attempt_count), cell_style)])
        if time_window:
            rows.append([_cell(t["time_window"], cell_lbl), _cell(html.escape(time_window), cell_style)])
        if pattern:
            rows.append([_cell(t["pattern"], cell_lbl),            _cell(html.escape(pattern), cell_style)])

    if confidence_level:
        rows.append([_cell(t["confidence"], cell_lbl), _cell(html.escape(str(confidence_level)), cell_style)])

    if rows:
        lbl_bg = {"yes": colors.HexColor("#FDECEA"), "suspicious": colors.HexColor("#FFF8E1")}.get(detected, CARD_BG)
        t = Table(rows, colWidths=[4.5 * cm, 12.5 * cm])
        t.setStyle(TableStyle([
            ("BACKGROUND",   (0, 0), (0, -1), lbl_bg),
            ("BACKGROUND",   (1, 0), (1, -1), BG),
            ("GRID",         (0, 0), (-1, -1), 0.4, BORDER),
            ("FONTNAME",     (0, 0), (0, -1), FONTS["bold"]),
            ("VALIGN",       (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING",  (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING",   (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING",(0, 0), (-1, -1), 5),
        ]))
        story.append(t)
        story.append(Spacer(1, 8))


def _add_technical_fix_section(story, technical_fix, body_style, heading_style, t=LABELS["es"]):
    """Agrega la sección de Solución Técnica."""
    if not technical_fix:
        return
    immediate = technical_fix.get("immediate", "")
    definitive = technical_fix.get("definitive", "")
    if not immediate and not definitive:
        return
    story.append(Paragraph(t["technical_fix"], heading_style))
    if immediate:
        story.append(Paragraph(f"<b>{t['fix_immediate']}:</b> {html.escape(str(immediate))}", body_style))
    if definitive:
        story.append(Paragraph(f"<b>{t['fix_definitive']}:</b> {html.escape(str(definitive))}", body_style))
    story.append(Spacer(1, 4))


def _add_actions_section(story, actions, body_style, heading_style, t=LABELS["es"]):
    """Agrega la sección de Acciones Tomadas al PDF."""
    if not actions:
        return
    real_actions = [a for a in actions if a and not is_no_action(a)]
    if not real_actions:
        return
    story.append(Paragraph(t["actions_taken"], heading_style))
    for action in real_actions:
        story.append(Paragraph(f"• {html.escape(str(action))}", body_style))


def _add_action_items_section(story, action_items, body_style, heading_style, t=LABELS["es"]):
    """Agrega la sección de Tareas de Seguimiento al PDF."""
    if not action_items:
        return
    story.append(Paragraph(t["action_items"], heading_style))
    for item in action_items:
        prio     = str(item.get("priority", "MEDIUM")).upper()
        prio_hex = PRIORITY_HEX.get(prio, YELLOW)
        label    = html.escape(priority_name(prio, t).upper())
        desc     = html.escape(str(item.get("description", "")))
        owner    = html.escape(owner_name(item.get("owner"), t))
        # Bloque de color con la palabra, como la etiqueta de prioridad de la app.
        chip = (f"<span backColor='#{prio_hex}' color='#{block_text_hex(prio_hex)}'>"
                f"<b>&nbsp;{label}&nbsp;</b></span>")
        story.append(Paragraph(
            f"{chip}&nbsp; {desc} — <i>{owner}</i>",
            body_style,
        ))


def _add_lessons_section(story, lessons, body_style, heading_style, t=LABELS["es"]):
    """Agrega la sección de Lecciones Aprendidas al PDF."""
    if not lessons:
        return
    story.append(Paragraph(t["lessons"], heading_style))
    for i, lesson in enumerate(lessons, 1):
        story.append(Paragraph(f"{i}. {html.escape(str(lesson))}", body_style))


def _add_monitoring_section(story, recs, body_style, heading_style, t=LABELS["es"]):
    """Agrega la sección de Recomendaciones de Monitoreo al PDF."""
    if not recs:
        return
    story.append(Paragraph(t["monitoring"], heading_style))
    for rec in recs:
        story.append(Paragraph(f"• {html.escape(str(rec))}", body_style))


def _add_design_issues_section(story, design_issues, body_style, heading_style, t=LABELS["es"]):
    """Agrega problemas de diseño detectados como texto plano con bullet naranja."""
    if not design_issues or len(design_issues) == 0:
        return
    story.append(Paragraph(t["design_issues"], heading_style))
    issue_style = ParagraphStyle("design_issue", parent=body_style,
                                 leftIndent=8, spaceAfter=4)
    for issue in design_issues:
        if issue and issue.strip():
            story.append(Paragraph(
                f"<font color='#{RED}'><b>•</b></font> {html.escape(str(issue))}",
                issue_style,
            ))
    story.append(Spacer(1, 8))


def _add_sre_metrics_section(story, sre_metrics, heading_style, cell_style, cell_lbl, t=LABELS["es"]):
    """Agrega métricas SRE específicas — tabla con cabecera violeta y labels en bold."""
    if not sre_metrics or not any(sre_metrics.values()):
        return
    story.append(Paragraph(t["sre_metrics"], heading_style))
    hdr_style = ParagraphStyle("sre_hdr", parent=cell_style,
                               fontName=FONTS["bold"], textColor=colors.white)
    rows = [[_cell(t["metric"], hdr_style), _cell(t["target"], hdr_style)]]
    for key, label in t["sre"].items():
        val = sre_metrics.get(key, "")
        if isinstance(val, str):
            val = val.strip()
        if not is_missing(val):
            rows.append([_cell(label, cell_lbl), _cell(html.escape(str(val)), cell_style)])
    if len(rows) > 1:
        t = Table(rows, colWidths=[5 * cm, 12 * cm], repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, 0),  INK),
            ("ROWBACKGROUNDS",(0, 1), (-1, -1), [CARD_BG, BG]),
            ("GRID",          (0, 0), (-1, -1), 0.4, BORDER),
            ("FONTNAME",      (0, 1), (0, -1),  FONTS["bold"]),
            ("VALIGN",        (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING",   (0, 0), (-1, -1), 6),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 6),
            ("TOPPADDING",    (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(t)
        story.append(Spacer(1, 8))


def _format_created_at(created_at: str | None, timezone_name: str = "UTC") -> str:
    """Formatea el timestamp de BD a la hora local del usuario."""
    dt_utc = None
    if created_at:
        try:
            dt_utc = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            if dt_utc.tzinfo is None:
                dt_utc = dt_utc.replace(tzinfo=timezone.utc)
            else:
                dt_utc = dt_utc.astimezone(timezone.utc)
        except (ValueError, AttributeError):
            pass

    if dt_utc is None:
        dt_utc = datetime.now(timezone.utc)

    try:
        user_tz = ZoneInfo(timezone_name)
        dt_local = dt_utc.astimezone(user_tz)
        offset_str = dt_local.strftime("%z")
        offset_fmt = f"UTC{offset_str[:3]}:{offset_str[3:]}"
        return dt_local.strftime("%Y-%m-%d %H:%M") + f" ({offset_fmt})"
    except (ZoneInfoNotFoundError, TypeError, ValueError):
        return dt_utc.strftime("%Y-%m-%d %H:%M") + " UTC"


def generate_pdf(postmortem: dict, created_at: str | None = None, timezone_name: str = "UTC") -> bytes:
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=2 * cm,
        leftMargin=2 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
    )

    styles = getSampleStyleSheet()
    styles["Normal"].fontName = FONTS["body"]

    title_style   = ParagraphStyle("Title",   parent=styles["Normal"], fontSize=17, textColor=TEXT,     spaceAfter=4,  fontName=FONTS["heading"], leading=21, wordWrap='CJK')
    heading_style = ParagraphStyle("Heading", parent=styles["Normal"], fontSize=11, textColor=ACCENT,   spaceAfter=5,  spaceBefore=16, fontName=FONTS["heading"])
    body_style    = ParagraphStyle("Body",    parent=styles["Normal"], fontSize=9,  textColor=TEXT,     spaceAfter=4,  leading=13)
    small_style   = ParagraphStyle("Small",   parent=styles["Normal"], fontSize=8,  textColor=TEXT_SEC, spaceAfter=2)
    cell_style    = ParagraphStyle("Cell",    parent=styles["Normal"], fontSize=8,  textColor=TEXT,     leading=11,    wordWrap='CJK')
    cell_hdr      = ParagraphStyle("CellHdr", parent=styles["Normal"], fontSize=8,  textColor=colors.white, fontName=FONTS["bold"], leading=11)
    cell_lbl      = ParagraphStyle("CellLbl", parent=styles["Normal"], fontSize=8,  textColor=TEXT,   fontName=FONTS["bold"], leading=11)
    brand_style   = ParagraphStyle("Brand",   parent=styles["Normal"], fontSize=8,  textColor=ACCENT,   fontName=FONTS["heading"])
    sev_badge     = ParagraphStyle("SevBadge",parent=styles["Normal"], fontSize=9,  textColor=colors.white, fontName=FONTS["bold"], alignment=TA_CENTER)
    sev_word      = ParagraphStyle("SevWord", parent=styles["Normal"], fontSize=7.5, textColor=INK, fontName=FONTS["heading"], alignment=TA_CENTER)

    postmortem = _pdf_safe(localize_fixed_phrases(normalize_postmortem(postmortem)))
    t = labels_for(postmortem)
    severity  = postmortem.get("severity", "P3")
    if severity not in SEVERITY_HEX:
        severity = "P3"
    sev_color = SEVERITY_COLORS[severity]
    sev_badge.textColor = colors.HexColor(f"#{block_text_hex(SEVERITY_HEX[severity])}")
    # El bloque blanco de P3 no se ve sobre el papel: la línea bajo el título va en tinta.
    rule_color = INK if severity == "P3" else sev_color

    story = []

    # ── Header ──────────────────────────────────────────────────────
    # Distintivo como el de la app: bloque de color con el código y, al lado, la palabra.
    header_top = Table(
        [[Paragraph("POSTMORTEM.AI", brand_style),
          Paragraph(f"<b>{severity}</b>", sev_badge),
          Paragraph(html.escape(t["severity"][severity].upper()), sev_word)]],
        colWidths=[PAGE_WIDTH - 4.3 * cm, 1.2 * cm, 3.1 * cm]
    )
    header_top.setStyle(TableStyle([
        ("BACKGROUND",   (1, 0), (1, 0), sev_color),
        ("BOX",          (1, 0), (2, 0), 0.75, INK),
        ("LINEBEFORE",   (2, 0), (2, 0), 0.75, INK),
        ("VALIGN",       (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING",  (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING",   (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 4),
        ("LEFTPADDING",  (1, 0), (2, 0), 4),
        ("RIGHTPADDING", (1, 0), (2, 0), 4),
    ]))
    story.append(header_top)
    story.append(Spacer(1, 4))

    story.append(Paragraph(html.escape(postmortem.get("title") or t["untitled"]), title_style))
    story.append(Paragraph(
        f"{t['generated']} {_format_created_at(created_at, timezone_name)}",
        small_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=rule_color, spaceAfter=10))

    # ── Resumen Ejecutivo ────────────────────────────────────────────
    story.append(Paragraph(t["summary"], heading_style))
    story.append(Paragraph(html.escape(postmortem.get("summary", "")), body_style))

    # ── Clasificación del Error y Contexto ───────────────────────────
    _add_error_classification_section(
        story,
        postmortem.get("error_classification"),
        postmortem.get("context"),
        heading_style, cell_style, cell_lbl, t,
    )

    # ── Timeline ────────────────────────────────────────────────────
    _add_timeline_section(story, postmortem.get("timeline", []), cell_hdr, cell_style, heading_style, t)

    # ── Análisis de Causa Raíz ───────────────────────────────────────
    story.append(Paragraph(t["root_cause"], heading_style))
    root_cause_text = html.escape(postmortem.get("root_cause", ""))
    root_cause_text = re.sub(
        r"\b(" + "|".join(re.escape(kw) for kw in ROOT_CAUSE_KEYWORDS) + r"):",
        lambda m: f"<b><font color='#{RED}'>{m.group(1)}:</font></b>",
        root_cause_text,
    )
    story.append(Paragraph(root_cause_text, body_style))

    # ── Evidencia ────────────────────────────────────────────────────
    _add_evidence_section(story, postmortem.get("evidence_lines", []), body_style, heading_style, t)

    # ── Impacto ──────────────────────────────────────────────────────
    story.append(Paragraph(t["impact"], heading_style))
    impact = postmortem.get("impact", {})
    impact_rows = [
        [_cell(t[label_key], cell_lbl), _cell(html.escape(value_or_no_data(impact.get(key), t)), cell_style)]
        for label_key, key in [
            ("users_affected", "users_affected"),
            ("duration",       "duration"),
            ("services",       "services_affected"),
            ("revenue",        "revenue_impact"),
        ]
    ]
    impact_table = Table(impact_rows, colWidths=[4.5 * cm, 12.5 * cm])
    impact_table.setStyle(TableStyle([
        ("BACKGROUND",   (0, 0), (0, -1), CARD_BG),
        ("BACKGROUND",   (1, 0), (1, -1), BG),
        ("GRID",         (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN",       (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING",  (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING",   (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 5),
    ]))
    story.append(impact_table)
    story.append(Spacer(1, 8))

    # ── Evaluación de Seguridad ─────────────────────────────────────
    _add_security_and_confidence(
        story,
        postmortem.get("security_assessment"),
        postmortem.get("confidence_level"),
        postmortem.get("attack_analysis"),
        heading_style, cell_style, cell_lbl, t,
    )

    # ── Solución Técnica ─────────────────────────────────────────────
    _add_technical_fix_section(story, postmortem.get("technical_fix"), body_style, heading_style, t)

    # ── Problemas de Diseño ──────────────────────────────────────────
    _add_design_issues_section(story, postmortem.get("design_issues", []), body_style, heading_style, t)

    # ── Acciones Tomadas ─────────────────────────────────────────────
    _add_actions_section(story, postmortem.get("actions_taken", []), body_style, heading_style, t)

    # ── Tareas de Seguimiento ────────────────────────────────────────
    _add_action_items_section(story, postmortem.get("action_items", []), body_style, heading_style, t)

    # ── Lecciones Aprendidas ─────────────────────────────────────────
    _add_lessons_section(story, postmortem.get("lessons_learned", []), body_style, heading_style, t)

    # ── Recomendaciones de Monitoreo ─────────────────────────────────
    _add_monitoring_section(story, postmortem.get("monitoring_recommendations", []), body_style, heading_style, t)

    # ── Métricas SRE ─────────────────────────────────────────────────
    _add_sre_metrics_section(
        story,
        postmortem.get("sre_metrics", {}),
        heading_style, cell_style, cell_lbl, t,
    )

    # ── Pie en cada página: marca, enlace y número de página ─────────
    footer = Paragraph(footer_text(t), small_style)

    def draw_footer(canvas, document):
        canvas.saveState()
        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.6)
        y = document.bottomMargin - 0.5 * cm
        canvas.line(document.leftMargin, y, document.leftMargin + document.width, y)
        _, height = footer.wrap(document.width - 1.2 * cm, document.bottomMargin)
        footer.drawOn(canvas, document.leftMargin, y - 0.15 * cm - height)
        canvas.setFont(FONTS["mono"], 7.5)
        canvas.setFillColor(TEXT_SEC)
        canvas.drawRightString(document.leftMargin + document.width, y - 0.15 * cm - 8, str(document.page))
        canvas.restoreState()

    doc.build(story, onFirstPage=draw_footer, onLaterPages=draw_footer)
    return buffer.getvalue()
