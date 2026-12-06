"""
Reduce un log largo para que quepa en el presupuesto de caracteres del modelo
sin perder las líneas que explican el incidente.

1. Si cabe, no se toca.
2. Si no cabe, se agrupan las líneas repetidas (misma plantilla una vez quitados números,
   horas e IDs). Las líneas con nivel WARN/ERROR o con palabras de cambio (deploy, config…)
   nunca se agrupan: sus valores importan.
3. Si aún no cabe, se eligen líneas por prioridad (errores, causas, avisos, inicio y final)
   y se mantienen en su orden original, con un marcador donde se omitieron líneas.

Los marcadores van en líneas propias para que el modelo cite líneas reales del log.
"""
import re

_ERROR = re.compile(r"\b(?:ERROR|FATAL|CRITICAL|PANIC|EXCEPTION|Traceback|Caused by)\b", re.IGNORECASE)
_WARN = re.compile(r"\b(?:WARN|WARNING)\b", re.IGNORECASE)
_CHANGE = re.compile(
    r"\b(?:deploy\w*|rollout|release[ds]?|rollback|revert\w*|config\w*|migrat\w*|restart\w*|"
    r"version|changed|scaled|terraform|permission|denied|AccessDenied|expir\w*|oom\w*|killed|"
    r"restored|removed|disabled|enabled|upgrade\w*|downgrade\w*|cert\w*)\b",
    re.IGNORECASE,
)
_CONTINUATION = re.compile(r"^(?:\s+\S|at\s|Caused by)")
_VARIABLE = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?Z?"
    r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
    r"|\b[0-9a-f]{12,}\b|\d+",
    re.IGNORECASE,
)
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")

_EDGE_LINES = 5
OMITTED_MARKER = "[... {n} lines omitted ...]"
REPEATED_MARKER = "[... line above repeated {n} more times{last} ...]"


def _is_signal(line: str) -> bool:
    return bool(_ERROR.search(line) or _WARN.search(line) or _CHANGE.search(line))


def _repeat_marker(count: int, last_line: str) -> str:
    ts = _TIMESTAMP.search(last_line)
    return REPEATED_MARKER.format(n=count, last=f", last at {ts.group(0)}" if ts else "")


def collapse_repeats(lines: list[str]) -> tuple[list[str], int]:
    """Deja la primera aparición de cada plantilla repetida y un marcador con cuántas más hubo.

    Devuelve (líneas, número de líneas agrupadas). Las líneas de señal no se agrupan."""
    groups: dict[str, dict] = {}
    entries: list[tuple[str, str | None]] = []
    for line in lines:
        if not line.strip():
            continue
        if _is_signal(line) or _CONTINUATION.match(line):
            entries.append((line, None))
            continue
        key = _VARIABLE.sub("#", line).strip()
        group = groups.get(key)
        if group:
            group["count"] += 1
            group["last"] = line
            continue
        groups[key] = {"count": 1, "last": line}
        entries.append((line, key))

    out, collapsed = [], 0
    for line, key in entries:
        out.append(line)
        extra = groups[key]["count"] - 1 if key else 0
        if extra:
            out.append(_repeat_marker(extra, groups[key]["last"]))
            collapsed += extra
    return out, collapsed


def _base_score(index: int, line: str, total: int) -> int:
    score = 0
    if _ERROR.search(line):
        score += 6
    elif _WARN.search(line):
        score += 4
    if _CHANGE.search(line):
        score += 5
    if index < _EDGE_LINES or index >= total - _EDGE_LINES:
        score += 2
    return score


def _scores(lines: list[str]) -> list[int]:
    total = len(lines)
    scores = [_base_score(i, line, total) for i, line in enumerate(lines)]
    for i, line in enumerate(lines):
        if i and _CONTINUATION.match(line):
            # Las líneas de una traza siguen la prioridad de la línea que las abre.
            scores[i] = max(scores[i], scores[i - 1] - 1)
        elif i + 1 < total and _ERROR.search(lines[i + 1]):
            # La línea anterior a un error suele dar el contexto.
            scores[i] += 1
        if line.startswith("[... line above repeated"):
            scores[i] = scores[i - 1]
    return scores


def _marker_delta(i: int, total: int, chosen: set) -> int:
    """Cuántos marcadores de omisión más (o menos) hay al elegir la línea i.

    La línea estaba dentro de un hueco con un marcador; al elegirla, quedan un hueco a cada
    lado que siga abierto."""
    left_open = i > 0 and (i - 1) not in chosen
    right_open = i < total - 1 and (i + 1) not in chosen
    return int(left_open) + int(right_open) - 1


def _select(lines: list[str], budget: int) -> list[str]:
    scores = _scores(lines)
    total = len(lines)
    marker = len(OMITTED_MARKER.format(n=total)) + 1
    chosen, used = set(), marker  # al principio todo es un único hueco
    for i in sorted(range(total), key=lambda k: (-scores[k], k)):
        cost = len(lines[i]) + 1 + _marker_delta(i, total, chosen) * marker
        if used + cost <= budget:
            chosen.add(i)
            used += cost
    out, skipped = [], 0
    for i, line in enumerate(lines):
        if i not in chosen:
            skipped += 1
            continue
        if skipped:
            out.append(OMITTED_MARKER.format(n=skipped))
            skipped = 0
        out.append(line)
    if skipped:
        out.append(OMITTED_MARKER.format(n=skipped))
    return out


def _fit_text(text: str, budget: int) -> str:
    """Respaldo para entradas sin líneas que quepan (por ejemplo, una sola línea enorme)."""
    marker = "\n[... cut ...]\n"
    keep = max(budget - len(marker), 0)
    return text[: keep * 2 // 3] + marker + text[len(text) - keep // 3:]


def reduce_log(text: str, max_chars: int) -> tuple[str, dict | None]:
    """Devuelve (texto que cabe en max_chars, resumen del recorte o None si no hizo falta)."""
    if len(text) <= max_chars:
        return text, None

    original = text.splitlines()
    lines, collapsed = collapse_repeats(original)
    reduced = "\n".join(lines)
    if len(reduced) > max_chars:
        selected = _select(lines, max_chars)
        reduced = "\n".join(selected) if any(not s.startswith("[... ") for s in selected) else ""
        if not reduced or len(reduced) > max_chars:
            reduced = _fit_text(text, max_chars)

    kept = [line for line in reduced.splitlines() if line and not line.startswith("[... ")]
    signal_total = sum(1 for line in original if _ERROR.search(line) or _WARN.search(line))
    signal_kept = sum(1 for line in kept if _ERROR.search(line) or _WARN.search(line))
    return reduced, {
        "original_lines": len(original),
        "sent_lines": len(kept),
        "collapsed_lines": collapsed,
        "omitted_lines": max(sum(1 for line in original if line.strip()) - len(kept) - collapsed, 0),
        "original_chars": len(text),
        "sent_chars": len(reduced),
        "signal_lines": signal_total,
        "signal_lines_sent": signal_kept,
    }
