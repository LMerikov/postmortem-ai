"""Forma de las listas de objetos del postmortem (`timeline`, `action_items`).

El modelo a veces devuelve un elemento como texto en vez de objeto, a veces con el objeto
codificado en JSON dentro del texto:

    "action_items": [{"priority": "HIGH", ...}, "{\"priority\":\"HIGH\",\"description\":\"...\"}"]

La interfaz y los exportadores esperan objetos, así que antes de guardar, mostrar o exportar:
- un texto con un objeto JSON se decodifica;
- un texto normal pasa a ser el campo principal (`description` o `event`);
- cualquier otra cosa (números, listas, None, textos vacíos) se descarta.
"""
import json

# Campo que recibe un texto suelto en cada lista.
_TEXT_FIELD = {"timeline": "event", "action_items": "description"}

# Campos sin los que un postmortem del modelo no es un postmortem: un modelo
# local con la ventana de contexto corta (Ollama por defecto: 4096) puede
# responder 200 con el prompt truncado y un objeto vacío o casi vacío. Eso
# debe fallar, no mostrarse como un análisis correcto.
#
# Regla (relajada a petición del mantenedor): solo se exige un `title` no
# vacío más al menos una de `timeline` / `action_items` no vacía. Un
# incidente vago descrito solo en texto puede no tener timeline pero sí
# acciones (o viceversa), y eso es un análisis válido, no un 500.
REQUIRED_POSTMORTEM_FIELDS = ("title", "timeline", "action_items")


def missing_required_fields(postmortem) -> list:
    """Required fields that are absent or empty in a (normalized) postmortem.

    `title` must be a non-empty string, and at least one of
    `timeline`/`action_items` must be a non-empty list (checked after
    `normalize_postmortem`, which turns a lone string/dict into a one-item
    list and unusable values into []). When both lists are empty, both are
    reported as missing.
    """
    if not isinstance(postmortem, dict):
        return list(REQUIRED_POSTMORTEM_FIELDS)
    missing = []
    title = postmortem.get("title")
    if not isinstance(title, str) or not title.strip():
        missing.append("title")
    has_timeline = isinstance(postmortem.get("timeline"), list) and postmortem.get("timeline")
    has_action_items = isinstance(postmortem.get("action_items"), list) and postmortem.get("action_items")
    if not (has_timeline or has_action_items):
        missing.extend(("timeline", "action_items"))
    return missing


def _as_object(item, text_field):
    if isinstance(item, dict):
        return item
    if not isinstance(item, str):
        return None
    text = item.strip()
    if not text:
        return None
    if text.startswith("{"):
        try:
            decoded = json.loads(text)
        except ValueError:
            decoded = None
        if isinstance(decoded, dict):
            return decoded
    return {text_field: text}


def normalize_postmortem(postmortem):
    """Copia del postmortem con `timeline` y `action_items` como listas de objetos."""
    if not isinstance(postmortem, dict):
        return postmortem
    result = dict(postmortem)
    for field, text_field in _TEXT_FIELD.items():
        if field not in result:
            continue
        items = result[field]
        if not isinstance(items, list):
            items = [items] if isinstance(items, (str, dict)) else []
        result[field] = [obj for obj in (_as_object(i, text_field) for i in items) if obj is not None]
    return result
