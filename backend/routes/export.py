import logging
from flask import Blueprint, request, jsonify, Response
from services.markdown_generator import generate_markdown
from services.pdf_generator import generate_pdf
from models.postmortem import get_postmortem_by_id

export_bp = Blueprint("export", __name__)
logger = logging.getLogger(__name__)


_STRING_FIELDS = ("title", "summary", "root_cause")


def _validate_postmortem_fields(postmortem: dict) -> dict | None:
    """Reject present top-level fields whose type would crash the exporters.

    Missing fields are fine: the generators fall back to empty values. A present
    field of the wrong type (a number, list or object where text is expected, or a
    non-object ``security_assessment``) would raise deep inside the generators and
    surface as a 500, so return a clear 400 instead.
    """
    if not isinstance(postmortem, dict):
        return {"error": "postmortem must be an object", "status": 400}
    for field in _STRING_FIELDS:
        if field in postmortem and not isinstance(postmortem[field], str):
            return {"error": f"{field} must be a string", "status": 400}
    if "security_assessment" in postmortem:
        value = postmortem["security_assessment"]
        if value is not None and not isinstance(value, dict):
            return {"error": "security_assessment must be an object", "status": 400}
    return None


def _get_created_at(postmortem: dict, postmortem_id: str | None = None) -> str | None:
    """Obtiene la hora real de creación desde la BD usando el ID del postmortem."""
    postmortem_id = postmortem_id or postmortem.get("id")
    if not postmortem_id or not isinstance(postmortem_id, str):
        return None
    try:
        db_record = get_postmortem_by_id(postmortem_id)
        if db_record:
            return db_record.get("created_at")
    except Exception:
        pass
    return None


def _time_options(data: dict, postmortem: dict) -> dict:
    """Hora de creación y zona del usuario, iguales para el PDF y el Markdown (ver export_time)."""
    return {
        "created_at": _get_created_at(postmortem, data.get("postmortem_id")),
        "timezone_name": data.get("timezone", "UTC"),
        "utc_offset": data.get("utc_offset"),
    }


@export_bp.route("/api/export/markdown", methods=["POST"])
def export_markdown():
    data = request.get_json(force=True)
    postmortem = data.get("postmortem")
    if not postmortem:
        return jsonify({"error": "postmortem data required"}), 400

    error = _validate_postmortem_fields(postmortem)
    if error:
        return jsonify(error), error["status"]

    try:
        md = generate_markdown(postmortem, **_time_options(data, postmortem))
        filename = postmortem.get("title", "postmortem").replace(" ", "_").lower()[:50]
        return Response(
            md,
            mimetype="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="{filename}.md"'},
        )
    except Exception as e:
        logger.error("Markdown export failed: %s", e, exc_info=True)
        return jsonify({"error": "Markdown export failed"}), 500


@export_bp.route("/api/export/pdf", methods=["POST"])
def export_pdf():
    data = request.get_json(force=True)
    postmortem = data.get("postmortem")
    if not postmortem:
        return jsonify({"error": "postmortem data required"}), 400

    error = _validate_postmortem_fields(postmortem)
    if error:
        return jsonify(error), error["status"]

    try:
        pdf_bytes = generate_pdf(postmortem, **_time_options(data, postmortem))
        filename = postmortem.get("title", "postmortem").replace(" ", "_").lower()[:50]
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'},
        )
    except Exception as e:
        logger.error("PDF export failed: %s", e, exc_info=True)
        return jsonify({"error": "PDF export failed"}), 500
