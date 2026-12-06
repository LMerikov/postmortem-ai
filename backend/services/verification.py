"""
Comprueba la respuesta del modelo contra el log que recibió.

El prompt prohíbe inventar, pero no basta: con una descripción en texto libre el modelo
llega a escribir líneas de log, horas, versiones y acciones que no existen. Aquí se
comprueba de forma determinista lo que se puede comprobar:

- evidence_lines y las citas de la sección EVIDENCIA de root_cause: tienen que aparecer en el log.
- timeline: si una entrada lleva hora de reloj, esa hora tiene que aparecer en el log.
- actions_taken: si una acción menciona una versión u hora, tiene que aparecer en el log.

Lo que no pasa se quita y queda anotado en `_verification`, para que la interfaz lo muestre.
Las versiones y horas del resumen, el título y el resto de la causa raíz no se pueden quitar
sin reescribir el texto: solo se anotan en `unverified_mentions`.

Si se quitó algo, la confianza declarada por el modelo se limita (50 %, o 30 % si no queda
ninguna cita comprobada).
"""
import re
import unicodedata

VERSION = 1

TEXT = {
    "es": {
        "no_actions": "Ninguna acción de mitigación registrada en los logs",
        "no_evidence": "Ninguna de las citas de esta sección aparece en los logs.",
    },
    "en": {
        "no_actions": "No mitigation actions recorded in the logs",
        "no_evidence": "None of the quotes in this section appear in the logs.",
    },
}

CONFIDENCE_CAP = 50
CONFIDENCE_CAP_NO_EVIDENCE = 30

_CLOCK = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?::\d{2})?(?![\d])")
# Cuantificadores posesivos: sin retroceso aunque la entrada sea larga (Python 3.11+).
_VERSION_TOKEN = re.compile(r"(?<![\w.])v?+\d++(?:\.\d++){1,3}+(?!\w)(?!\.\d)")
# Fechas y horas: se comparan como un solo token para aceptar "2026-01-01T10:05:00Z"
# frente a "2026-01-01 10:05:00" en el log.
_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[t ]\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?(?:z|[+-]\d{2}:?\d{2})?)?"
    r"|\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?(?:z)?"
)
_ELLIPSIS = re.compile(r"\.{3,}|…")
_LEADING_CLOCK = re.compile(r"^\[?\s*\d{1,2}:\d{2}(?::\d{2})?\s*\]?\s*[-–:]?\s*")
_QUOTED = re.compile(r'"([^"\n]{4,})"|«([^»\n]{4,})»|`([^`\n]{4,})`')
_RC_LABEL = re.compile(
    r"\b(TRIGGER INICIAL|CAUSA MÁS PROBABLE|TRIGGER|CASCADA|CASCADE|EVIDENCIA|EVIDENCE|CONCLUSI[ÓO]N)\s*:",
    re.IGNORECASE,
)
_MIN_FRAGMENT = 4
_STARTS_WITH_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}")


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text))
    text = text.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    return re.sub(r"\s+", " ", text).strip().lower()


def _strip_wrapping(text: str) -> str:
    """Quita lo que el modelo añade alrededor de una cita: viñeta, hora delante, comillas, corchetes."""
    text = str(text).replace("“", '"').replace("”", '"').strip()
    text = re.sub(r"^[-*•]\s+", "", text)
    for _ in range(3):
        before = text
        text = _LEADING_CLOCK.sub("", text) if _LEADING_CLOCK.match(text) and len(text) > 12 else text
        text = text.strip().rstrip(".,;").strip()
        if _is_wrapped(text):
            text = text[1:-1].strip()
        if text == before:
            break
    return text


def _is_wrapped(text: str) -> bool:
    """Entre comillas, «» o corchetes que encierran todo el texto."""
    if len(text) < 2:
        return False
    if text[0] == text[-1] and text[0] in "\"'`":
        return True
    if text[0] == "«" and text[-1] == "»":
        return True
    return text[0] == "[" and text[-1] == "]" and _balanced(text[1:-1])


def _balanced(text: str) -> bool:
    depth = 0
    for char in text:
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def _without_timestamps(text: str) -> str:
    return re.sub(r"\s+", " ", _TIMESTAMP.sub(" <ts> ", text)).strip()


class Source:
    """El log normalizado una sola vez, con y sin marcas de tiempo."""

    def __init__(self, text: str):
        self.norm = _normalize(text)
        self.no_ts = _without_timestamps(self.norm)
        self.clocks = _clocks(text)


def _pieces_in_order(text: str, haystack: str) -> bool:
    pieces = [p.strip(" .,;") for p in _ELLIPSIS.split(text)]
    pieces = [p for p in pieces if len(p) >= _MIN_FRAGMENT]
    position = 0
    for piece in pieces:
        found = haystack.find(piece, position)
        if found < 0:
            return False
        position = found + len(piece)
    return True


def quote_in_source(quote: str, source: Source) -> bool:
    """True si la cita aparece en el log. Admite cortes con "..." si cada trozo aparece en orden,
    y marcas de tiempo escritas con otro formato."""
    text = _normalize(_strip_wrapping(quote))
    if not text:
        return True
    return _pieces_in_order(text, source.norm) or _pieces_in_order(_without_timestamps(text), source.no_ts)


def _clock_key(hours: str, minutes: str) -> str:
    return f"{int(hours):02d}:{minutes}"


def _clocks(text: str) -> set:
    return {_clock_key(h, m) for h, m in _CLOCK.findall(str(text))}


def _versions(text: str) -> set:
    return {v.lower().lstrip("v") for v in _VERSION_TOKEN.findall(str(text))}


def _unsupported_mentions(text: str, source: Source) -> list:
    """Versiones y horas del texto que no aparecen en el log."""
    missing = [c for c in sorted(_clocks(text)) if c not in source.clocks]
    for version in sorted(_versions(text)):
        if version not in source.norm and version.replace(".", "") not in source.norm:
            missing.append(version)
    return missing


def _bracket_groups(text: str) -> list:
    """Grupos [ ... ] de primer nivel, respetando corchetes anidados como "[queue]"."""
    groups, depth, start = [], 0, None
    for i, char in enumerate(text):
        if char == "[":
            if depth == 0:
                start = i
            depth += 1
        elif char == "]" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                groups.append(text[start:i + 1])
    return groups


def _evidence_candidates(body: str) -> list:
    """Citas dentro de la sección EVIDENCIA: grupos entre corchetes y textos entre comillas."""
    candidates = []
    for group in _bracket_groups(body):
        inner = group[1:-1].strip()
        if len(inner) > 12:  # "[08:30]" es una hora, no una cita
            candidates.append(group)
    outside = body
    for group in candidates:
        outside = outside.replace(group, " ")
    for match in _QUOTED.finditer(outside):
        candidates.append(next(g for g in match.groups() if g))
    # Sin corchetes ni comillas, pero la sección es una línea de log pegada tal cual.
    plain = body.strip().rstrip(".").strip()
    if not candidates and _STARTS_WITH_TIMESTAMP.match(plain):
        candidates.append(plain)
    return candidates


def _check_root_cause(root_cause: str, source: Source, text: dict):
    """Devuelve (texto, citas quitadas, citas comprobadas). Solo reescribe la sección EVIDENCIA."""
    hits = list(_RC_LABEL.finditer(root_cause))
    for i, hit in enumerate(hits):
        if hit.group(1).upper() not in ("EVIDENCIA", "EVIDENCE"):
            continue
        end = hits[i + 1].start() if i + 1 < len(hits) else len(root_cause)
        body = root_cause[hit.end():end]
        candidates = _evidence_candidates(body)
        good = [c for c in candidates if quote_in_source(c, source)]
        bad = [c for c in candidates if c not in good]
        if not bad:
            return root_cause, [], good
        new_body = "; ".join(good) if good else text["no_evidence"]
        if not new_body.endswith("."):
            new_body += "."
        rest = root_cause[end:]
        rebuilt = root_cause[:hit.end()] + " " + new_body + (" " + rest.lstrip() if rest.strip() else "")
        return rebuilt, [_strip_wrapping(c) for c in bad], good
    return root_cause, [], []


def _cap_confidence(value, cap: int):
    match = re.search(r"\d{1,3}", str(value or ""))
    if not match:
        return value, None
    current = int(match.group())
    if current <= cap:
        return value, None
    return f"{cap}%", value


def _is_relative(time_value) -> bool:
    """"T+00:03", "+5 min", "-00:10": tiempos relativos, que no se pueden comprobar contra el log."""
    return "+" in str(time_value) or str(time_value).strip().startswith("-")


def _check_evidence_lines(lines, source: Source):
    """Devuelve (citas que están en el log, citas que no)."""
    kept = [line for line in lines if quote_in_source(line, source)]
    return kept, [line for line in lines if line not in kept]


def _check_timeline(timeline, source: Source):
    """Devuelve (entradas que se conservan, entradas con una hora que no está en el log)."""
    kept, removed = [], []
    for entry in timeline:
        time_value = entry.get("time", "") if isinstance(entry, dict) else ""
        clocks = set() if _is_relative(time_value) else _clocks(time_value)
        if clocks and not clocks & source.clocks:
            removed.append({"time": entry.get("time"), "event": entry.get("event")})
        else:
            kept.append(entry)
    return kept, removed


def _check_actions(actions, source: Source, text: dict):
    """Devuelve (acciones que se conservan, acciones con versiones u horas que no están en el log)."""
    kept = [action for action in actions if not _unsupported_mentions(action, source)]
    removed = [action for action in actions if action not in kept]
    return kept or ([text["no_actions"]] if removed else []), removed


def _mentions(result: dict, source: Source) -> list:
    """Versiones y horas del título, el resumen y la causa raíz que no están en el log."""
    found = []
    for field in ("title", "summary", "root_cause"):
        for token in _unsupported_mentions(result.get(field, ""), source):
            if token not in found:
                found.append(token)
    return found


def verify_postmortem(postmortem: dict, source_text: str, language: str = "es") -> dict:
    """Copia del postmortem sin las afirmaciones que el log no respalda, con `_verification`."""
    if not isinstance(postmortem, dict):
        return postmortem
    text = TEXT.get(language, TEXT["es"])
    result = dict(postmortem)
    source = Source(source_text)
    removed = {"evidence_lines": [], "root_cause_evidence": [], "timeline": [], "actions_taken": []}

    kept_evidence, kept_rc = [], []
    if isinstance(result.get("evidence_lines"), list):
        kept_evidence, removed["evidence_lines"] = _check_evidence_lines(result["evidence_lines"], source)
        result["evidence_lines"] = kept_evidence
    if isinstance(result.get("root_cause"), str):
        result["root_cause"], removed["root_cause_evidence"], kept_rc = \
            _check_root_cause(result["root_cause"], source, text)
    if isinstance(result.get("timeline"), list):
        result["timeline"], removed["timeline"] = _check_timeline(result["timeline"], source)
    if isinstance(result.get("actions_taken"), list):
        result["actions_taken"], removed["actions_taken"] = _check_actions(result["actions_taken"], source, text)

    total_removed = sum(len(items) for items in removed.values())
    capped_from = None
    if total_removed:
        cap = CONFIDENCE_CAP if (kept_evidence or kept_rc) else CONFIDENCE_CAP_NO_EVIDENCE
        result["confidence_level"], capped_from = _cap_confidence(result.get("confidence_level"), cap)

    result["_verification"] = {
        "version": VERSION,
        "removed": removed,
        "removed_count": total_removed,
        "unverified_mentions": _mentions(result, source),
        "confidence_capped_from": capped_from,
    }
    return result
