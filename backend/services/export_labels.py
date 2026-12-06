"""
Textos de las exportaciones a Markdown y PDF, en el idioma del postmortem.

Cada postmortem guarda el idioma en que lo redactó el modelo ("language"); los
antiguos no lo tienen y están en español. Las etiquetas coinciden con las de la
interfaz (frontend/src/i18n/es.json y en.json).
"""
import re

REPO_URL = "https://github.com/LMerikov/postmortem-ai"

LABELS = {
    "es": {
        "severity": {"P0": "Crítica", "P1": "Alta", "P2": "Media", "P3": "Baja", "P4": "Informativa"},
        "priority": {"HIGH": "Alta", "MEDIUM": "Media", "LOW": "Baja"},
        "event_type": {
            "alert": "Alerta", "detection": "Detección", "escalation": "Escalamiento",
            "action": "Acción", "resolution": "Resolución", "info": "Info",
            "warning": "Aviso", "error": "Error", "critical": "Crítico",
        },
        "no_data": "Sin datos",
        "owner_tbd": "por asignar",
        "untitled": "Incidente sin título",
        # Markdown y PDF
        "severity_label": "Severidad",
        "generated": "Generado",
        "source": "Fuente",
        "summary": "Resumen ejecutivo",
        "classification": "Clasificación del error",
        "class_type": "Tipo",
        "class_name": "Error",
        "endpoint": "Endpoint",
        "parameters": "Parámetros",
        "origin": "Origen",
        "timeline": "Timeline",
        "time": "Hora",
        "event": "Evento",
        "type": "Tipo",
        "root_cause": "Análisis de causa raíz",
        "evidence": "Evidencia clave",
        "impact": "Impacto",
        "users_affected": "Usuarios afectados",
        "duration": "Duración",
        "services": "Servicios afectados",
        "revenue": "Impacto económico",
        "security": "Evaluación de seguridad",
        "status": "Estado",
        "details": "Detalle",
        "attempts": "Intentos",
        "time_window": "Ventana de tiempo",
        "pattern": "Patrón",
        "confidence": "Confianza",
        "security_state": {"yes": "ATAQUE DETECTADO", "suspicious": "SOSPECHOSO", "no": "Sin amenaza"},
        "technical_fix": "Solución técnica",
        "fix_immediate": "Solución inmediata",
        "fix_definitive": "Solución definitiva",
        "design_issues": "Problemas de diseño detectados",
        "actions_taken": "Acciones durante el incidente",
        "action_items": "Tareas de seguimiento",
        "owner": "Responsable",
        "lessons": "Lecciones aprendidas",
        "monitoring": "Recomendaciones de monitoreo",
        "sre_metrics": "Métricas SRE recomendadas",
        "metric": "Métrica",
        "target": "Objetivo",
        "sre": {
            "latency_percentiles": "Latencia (p95, p99)",
            "error_rates": "Tasas de error",
            "external_apis": "APIs externas",
            "resource_utilization": "Recursos",
        },
        "footer": "Generado con {brand}. Borrador generado por IA: verifica cada punto contra los logs.",
        "pdf_footer": "Generado con {brand}.",
    },
    "en": {
        "severity": {"P0": "Critical", "P1": "High", "P2": "Medium", "P3": "Low", "P4": "Info"},
        "priority": {"HIGH": "High", "MEDIUM": "Medium", "LOW": "Low"},
        "event_type": {
            "alert": "Alert", "detection": "Detection", "escalation": "Escalation",
            "action": "Action", "resolution": "Resolution", "info": "Info",
            "warning": "Warning", "error": "Error", "critical": "Critical",
        },
        "no_data": "No data",
        "owner_tbd": "unassigned",
        "untitled": "Untitled incident",
        "severity_label": "Severity",
        "generated": "Generated",
        "source": "Source",
        "summary": "Executive summary",
        "classification": "Error classification",
        "class_type": "Type",
        "class_name": "Error",
        "endpoint": "Endpoint",
        "parameters": "Parameters",
        "origin": "Origin",
        "timeline": "Timeline",
        "time": "Time",
        "event": "Event",
        "type": "Type",
        "root_cause": "Root cause analysis",
        "evidence": "Key evidence",
        "impact": "Impact",
        "users_affected": "Users affected",
        "duration": "Duration",
        "services": "Services affected",
        "revenue": "Revenue impact",
        "security": "Security assessment",
        "status": "Status",
        "details": "Details",
        "attempts": "Attempts",
        "time_window": "Time window",
        "pattern": "Pattern",
        "confidence": "Confidence",
        "security_state": {"yes": "ATTACK DETECTED", "suspicious": "SUSPICIOUS", "no": "No threat"},
        "technical_fix": "Technical fix",
        "fix_immediate": "Immediate fix",
        "fix_definitive": "Long-term fix",
        "design_issues": "Design issues found",
        "actions_taken": "Actions during the incident",
        "action_items": "Follow-up tasks",
        "owner": "Owner",
        "lessons": "Lessons learned",
        "monitoring": "Monitoring recommendations",
        "sre_metrics": "Recommended SRE metrics",
        "metric": "Metric",
        "target": "Target",
        "sre": {
            "latency_percentiles": "Latency (p95, p99)",
            "error_rates": "Error rates",
            "external_apis": "External APIs",
            "resource_utilization": "Resources",
        },
        "footer": "Generated with {brand}. AI-generated draft: check every point against the logs.",
        "pdf_footer": "Generated with {brand}.",
    },
}

# Etiquetas que el modelo pone en root_cause, en los dos idiomas.
ROOT_CAUSE_KEYWORDS = ["TRIGGER INICIAL", "CASCADA", "EVIDENCIA", "CONCLUSIÓN",
                       "TRIGGER", "CASCADE", "EVIDENCE", "CONCLUSION"]

# Marcadores de "no hay dato", en español o inglés, que no deben mostrarse como valor.
_MISSING = re.compile(
    r"^(unknown|desconocido|n/?a|none|ninguno|no identificado|not identified|"
    r"no aplica|not applicable)$",
    re.IGNORECASE,
)
# "Ninguna acción de mitigación..." / "No mitigation actions recorded..."
_NO_ACTIONS = re.compile(r"^\s*(ninguna|no mitigation|none)\b", re.IGNORECASE)


def language_of(postmortem: dict) -> str:
    language = str(postmortem.get("language") or "es").lower()
    return language if language in LABELS else "es"


def labels_for(postmortem: dict) -> dict:
    return LABELS[language_of(postmortem)]


def is_missing(value) -> bool:
    return value is None or not str(value).strip() or bool(_MISSING.match(str(value).strip()))


def value_or_no_data(value, labels: dict = LABELS["es"]) -> str:
    """El valor como texto, o "Sin datos"/"No data" si está vacío o es un marcador de ausencia."""
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(v) for v in value if not is_missing(v))
    return labels["no_data"] if is_missing(value) else str(value).strip()


def is_no_action(text) -> bool:
    return bool(_NO_ACTIONS.match(str(text or "")))


def severity_name(severity: str, labels: dict = LABELS["es"]) -> str:
    return labels["severity"].get(severity, severity)


def priority_name(priority: str, labels: dict = LABELS["es"]) -> str:
    return labels["priority"].get(str(priority).upper(), str(priority))


def event_type_name(event_type, labels: dict = LABELS["es"]) -> str:
    key = str(event_type or "").lower()
    return labels["event_type"].get(key, key.title())


def owner_name(owner, labels: dict = LABELS["es"]) -> str:
    text = str(owner or "").strip()
    return labels["owner_tbd"] if not text or text.upper() == "TBD" else text


# Frases fijas que el prompt muestra en español y el modelo a veces copia tal cual
# aunque se le pida inglés. Se traducen de forma determinista.
_EN_FIXED = [
    (re.compile(r"\bTRIGGER INICIAL\s*:"), "TRIGGER:"),
    (re.compile(r"\bCAUSA MÁS PROBABLE\s*:"), "TRIGGER:"),
    (re.compile(r"\bCASCADA\s*:"), "CASCADE:"),
    (re.compile(r"\bEVIDENCIA\s*:"), "EVIDENCE:"),
    (re.compile(r"\bCONCLUSI[ÓO]N\s*:"), "CONCLUSION:"),
]
_EN_VALUES = {
    "no identificado": "Not identified",
    "no aplica": "Not applicable",
    "sin indicios de ataque": "No signs of attack",
    "ninguna acción de mitigación registrada en los logs": "No mitigation actions recorded in the logs",
    "desconocido": "Unknown",
}


# Unidades de la duración (impact.duration). El prompt muestra el formato en español y el
# modelo a veces lo copia en un postmortem en inglés ("8 minutos 0 segundos").
_ES_DURATION_UNIT = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(d[ií]as?|horas?|minutos?|segundos?)\b", re.IGNORECASE)
_EN_UNIT = {"dia": "day", "día": "day", "hora": "hour", "minuto": "minute", "segundo": "second"}
_EN_DURATION_WORDS = [
    (re.compile(r"\b(days?|hours?|minutes?|seconds?)\s+y\s+(?=\d)"), r"\1 and "),
    (re.compile(r"\baproximadamente\b", re.IGNORECASE), "about"),
    (re.compile(r"\bmenos de\b", re.IGNORECASE), "less than"),
]


def _english_unit(match) -> str:
    number, unit = match.group(1), match.group(2).lower()
    singular = _EN_UNIT[unit.rstrip("s")]
    return f"{number} {singular if number in ('1', '1.0', '1,0') else singular + 's'}"


def _translate_duration(duration):
    """"8 minutos 0 segundos" → "8 minutes 0 seconds"; lo que no es una unidad no cambia."""
    if not isinstance(duration, str):
        return duration
    text = _ES_DURATION_UNIT.sub(_english_unit, duration)
    for pattern, replacement in _EN_DURATION_WORDS:
        text = pattern.sub(replacement, text)
    return text


def _translate_fixed_values(value):
    """Traduce los valores que son exactamente una frase fija; evidence_lines no se toca."""
    if isinstance(value, str):
        return _EN_VALUES.get(value.strip().rstrip(".").lower(), value)
    if isinstance(value, list):
        return [_translate_fixed_values(v) for v in value]
    if isinstance(value, dict):
        return {k: (v if k == "evidence_lines" else _translate_fixed_values(v)) for k, v in value.items()}
    return value


def _translate_root_cause_labels(root_cause: str) -> str:
    for pattern, label in _EN_FIXED:
        root_cause = pattern.sub(label, root_cause)
    return root_cause


def localize_fixed_phrases(postmortem: dict) -> dict:
    """En un postmortem en inglés, traduce las etiquetas y frases fijas que quedaron en español.

    No toca citas del log (evidence_lines, evidencia dentro de root_cause): solo
    las etiquetas y valores completos que coinciden con una frase fija.
    """
    if language_of(postmortem) != "en":
        return postmortem
    fixed = _translate_fixed_values(postmortem)
    if isinstance(fixed.get("root_cause"), str):
        fixed["root_cause"] = _translate_root_cause_labels(fixed["root_cause"])
    if isinstance(fixed.get("impact"), dict) and "duration" in fixed["impact"]:
        fixed["impact"] = {**fixed["impact"], "duration": _translate_duration(fixed["impact"]["duration"])}
    return fixed
