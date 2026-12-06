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
sin reescribir el texto: solo se anotan en `unverified_mentions`. Lo mismo con las cifras de
impact.users_affected e impact.revenue_impact que no están en el log (salvo 0 y la suma o
resta de dos cifras que sí están, como "214 + 1,284 = 1,498"). Una cifra cuenta como
respaldada si aparece en cualquier parte del log: en logs largos, las cifras pequeñas
(30, 60) suelen aparecer en otras líneas, así que esta comprobación solo detecta las que no
están en ninguna.

Si se quitó algo, la confianza declarada por el modelo se limita (50 %, o 30 % si no queda
ninguna cita comprobada).
"""
import re
import unicodedata

VERSION = 2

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
# Cifras: enteros, decimales y miles con separador ("4,812", "4.812", "99.7").
_NUMBER = re.compile(r"\d++(?:[.,]\d++)*+")
_THOUSANDS = re.compile(r"\d{1,3}(?:([.,])\d{3})(?:\1\d{3})*")
_IMPACT_FIELDS = ("users_affected", "revenue_impact")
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


_WORD = re.compile(r"[^\W\d_]+|\d+|_+")


def _tokens(text: str) -> list:
    """Palabras y números, sin puntuación ni corchetes. Las letras sueltas ("t" y "z" de una
    fecha ISO) no cuentan."""
    tokens = []
    for token in _WORD.findall(_normalize(text)):
        if token.startswith("_") or (len(token) == 1 and token.isalpha()):
            continue
        tokens.append(token.lstrip("0") or "0" if token.isdigit() else token)
    return tokens


def _number_values(raw: str) -> set:
    """Valores posibles de una cifra escrita: "4,812" puede ser 4812 o 4.812; "99,7" es 99.7."""
    values = set()
    if _THOUSANDS.fullmatch(raw):
        values.add(str(int(re.sub(r"[.,]", "", raw))))
    decimal = raw.replace(",", ".")
    if decimal.count(".") <= 1:
        whole, _, fraction = decimal.partition(".")
        fraction = fraction.rstrip("0")
        values.add(f"{int(whole)}.{fraction}" if fraction else str(int(whole)))
    return values


class Source:
    """El log normalizado una sola vez: texto entero, sin marcas de tiempo y por líneas en palabras."""

    def __init__(self, text: str):
        self.norm = _normalize(text)
        self.no_ts = _without_timestamps(self.norm)
        self.clocks = _clocks(text)
        self.numbers = set().union(*(_number_values(n) for n in _NUMBER.findall(str(text))))
        self.lines = [words for words in (set(_tokens(line)) for line in str(text).splitlines()) if words]

    def has_line_with(self, tokens: list) -> bool:
        """True si una sola línea del log contiene todas esas palabras y números."""
        wanted = set(tokens)
        return any(wanted <= words for words in self.lines)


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
    """True si la cita aparece en el log. Admite cortes con "...", marcas de tiempo escritas
    con otro formato y citas que dejan fuera o reordenan partes de una misma línea."""
    text = _normalize(_strip_wrapping(quote))
    if not text:
        return True
    if _pieces_in_order(text, source.norm) or _pieces_in_order(_without_timestamps(text), source.no_ts):
        return True
    # El modelo a veces quita corchetes, comillas o campos, o los reordena: se acepta si todas
    # las palabras y números de la cita están en una misma línea del log. Una cita inventada
    # trae palabras o números que esa línea no tiene.
    tokens = _tokens(text)
    return bool(tokens) and source.has_line_with(tokens)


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
    """Citas dentro de la sección EVIDENCIA.

    Primero los textos entre comillas, enteros: una línea citada puede llevar dentro
    etiquetas como "[invoice-worker]" que no son citas aparte. Después, los grupos entre
    corchetes que quedan fuera de las comillas y contienen una línea (con espacios); una
    etiqueta suelta o una hora como "[08:30]" no es una cita.
    """
    candidates = []
    outside = body
    for match in _QUOTED.finditer(body):
        candidates.append(next(g for g in match.groups() if g))
        outside = outside.replace(match.group(0), " ", 1)
    for group in _bracket_groups(outside):
        inner = group[1:-1].strip()
        if len(inner) > 12 and " " in inner:
            candidates.append(group)
    if candidates:
        return candidates
    # Sin comillas ni corchetes: líneas de log pegadas tal cual, separadas por ";" o saltos de línea.
    pieces = [p.strip().rstrip(".").strip() for p in re.split(r";\s+|\n", body)]
    return [p for p in pieces if _STARTS_WITH_TIMESTAMP.match(p)]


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


def _unsupported_figures(text: str, source: Source) -> list:
    """Cifras del texto que no están en el log. Se aceptan 0 y la suma o resta de dos cifras
    del mismo texto que sí están (un total o una diferencia calculados por el modelo)."""
    text = _CLOCK.sub(" ", _TIMESTAMP.sub(" ", str(text).lower()))
    figures = [(raw, _number_values(raw)) for raw in _NUMBER.findall(text)]
    supported = [float(v) for _, values in figures for v in values & source.numbers]
    derived = {a + b for a in supported for b in supported} | {abs(a - b) for a in supported for b in supported}
    missing = []
    for raw, values in figures:
        if values & source.numbers or any(float(v) == 0 or float(v) in derived for v in values):
            continue
        missing.append(raw)
    return missing


def _mentions(result: dict, source: Source) -> list:
    """Versiones y horas del título, el resumen y la causa raíz, y cifras del impacto, que no
    están en el log."""
    impact = result.get("impact") if isinstance(result.get("impact"), dict) else {}
    tokens = [token for field in ("title", "summary", "root_cause")
              for token in _unsupported_mentions(result.get(field, ""), source)]
    for field in _IMPACT_FIELDS:
        # En el impacto no hay versiones: "4.812" son 4812 usuarios, no una versión.
        value = impact.get(field) or ""
        tokens += [c for c in sorted(_clocks(value)) if c not in source.clocks]
        tokens += _unsupported_figures(value, source)
    return list(dict.fromkeys(tokens))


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
