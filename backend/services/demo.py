"""
Modo demo: devuelve postmortems ya generados para los incidentes de ejemplo.

Con DEMO_MODE activo, /api/analyze no llama a ningún modelo. Sirve para publicar
una demo sin clave de API y sin recibir logs de desconocidos. Los ejemplos están
en backend/demo/*.json: el log ficticio y el postmortem en español e inglés,
generados con el modelo real (scripts/generate_demo.py los regenera).
"""
import copy
import json
from functools import lru_cache
from pathlib import Path

DEMO_DIR = Path(__file__).resolve().parent.parent / "demo"


def _normalize(text: str) -> str:
    """Compara logs ignorando espacios al borde de cada línea y líneas vacías."""
    return "\n".join(line.strip() for line in str(text).splitlines() if line.strip())


@lru_cache(maxsize=1)
def _load() -> tuple:
    examples = []
    for path in sorted(DEMO_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        examples.append({"id": path.stem, "logs": data["logs"], "postmortem": data["postmortem"]})
    return tuple(examples)


def list_examples() -> list[dict]:
    """Ejemplos para el selector de la interfaz: id, logs, severidad y título por idioma."""
    return [
        {
            "id": ex["id"],
            "logs": ex["logs"],
            "severity": ex["postmortem"]["es"]["severity"],
            "title": {lang: pm["title"] for lang, pm in ex["postmortem"].items()},
        }
        for ex in _load()
    ]


def find_postmortem(content: str, language: str) -> dict | None:
    """El postmortem de demo para estos logs en ese idioma, o None si no es un ejemplo."""
    wanted = _normalize(content)
    for ex in _load():
        if _normalize(ex["logs"]) == wanted:
            postmortem = ex["postmortem"].get(language) or ex["postmortem"]["es"]
            return copy.deepcopy(postmortem)
    return None
