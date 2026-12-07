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
