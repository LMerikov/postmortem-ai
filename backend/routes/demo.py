from flask import Blueprint, jsonify

from config import Config
from services.demo import list_examples

demo_bp = Blueprint("demo", __name__)


@demo_bp.route("/api/demo", methods=["GET"])
def demo_info():
    """Indica si el servidor está en modo demo y, si lo está, qué ejemplos acepta."""
    return jsonify({
        "enabled": Config.DEMO_MODE,
        "examples": list_examples() if Config.DEMO_MODE else [],
    })
