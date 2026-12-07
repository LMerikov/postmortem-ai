"""Normaliza las formas que esperan la interfaz y los exportadores.

El modelo a veces devuelve un elemento como texto en vez de objeto, a veces con el objeto
codificado en JSON dentro del texto:

    "action_items": [{"priority": "HIGH", ...}, "{\"priority\":\"HIGH\",\"description\":\"...\"}"]

La interfaz y los exportadores esperan objetos, así que antes de guardar, mostrar o exportar:
- un texto con un objeto JSON se decodifica;
- un texto normal pasa a ser el campo principal (`description` o `event`);
- cualquier otra cosa (números, listas, None, textos vacíos) se descarta.

Los campos de objetos y listas de texto también aceptan sus contenedores codificados
en JSON. El texto suelto de una lista se conserva como un elemento; valores sin una
forma utilizable se vacían, sin fabricar datos. Una severidad inválida usa P3, igual
que el valor de respaldo de la interfaz. Los campos ausentes y los no reconocidos
se conservan tal cual.
"""
import json

# Campo que recibe un texto suelto en cada lista.
_TEXT_FIELD = {"timeline": "event", "action_items": "description"}
_STRING_LISTS = ("design_issues", "evidence_lines", "lessons_learned",
                 "monitoring_recommendations", "actions_taken")
_OBJECT_TEXT = {
    "impact": ("users_affected", "duration", "revenue_impact"),
    "technical_fix": ("immediate", "definitive"),
    "sre_metrics": ("latency_percentiles", "error_rates", "external_apis", "resource_utilization"),
}


def _decode_container(value, kind):
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except ValueError:
            pass
        else:
            if isinstance(decoded, kind):
                return decoded
    return value


def _string_list(value):
    value = _decode_container(value, list)
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    # Preserve exact supplied evidence; do not stringify arbitrary objects or numbers.
    return [item for item in value if isinstance(item, str) and item.strip()]


def _object_field(field, value, text_fields):
    value = _decode_container(value, dict)
    obj = dict(value) if isinstance(value, dict) else {}
    for key in text_fields:
        if key not in obj:
            continue
        item = obj[key]
        if field == "impact" and key == "users_affected" and type(item) in (int, float):
            continue
        obj[key] = item if isinstance(item, str) else ""
    if field == "impact" and "services_affected" in obj:
        obj["services_affected"] = _string_list(obj["services_affected"])
    return obj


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


def _object_list(items, text_field):
    if not isinstance(items, list):
        items = [items] if isinstance(items, (str, dict)) else []
    return [obj for obj in (_as_object(i, text_field) for i in items) if obj is not None]


def normalize_postmortem(postmortem):
    """Repara contenedores conocidos sin inventar contenido ni modificar la entrada."""
    if not isinstance(postmortem, dict):
        return postmortem
    result = dict(postmortem)
    if "severity" in result:
        severity = result["severity"]
        result["severity"] = severity if isinstance(severity, str) and severity in ("P0", "P1", "P2", "P3", "P4") else "P3"
    for field in _STRING_LISTS:
        if field in result:
            result[field] = _string_list(result[field])
    for field, text_fields in _OBJECT_TEXT.items():
        if field in result:
            result[field] = _object_field(field, result[field], text_fields)
    for field, text_field in _TEXT_FIELD.items():
        if field in result:
            result[field] = _object_list(result[field], text_field)
    return result
