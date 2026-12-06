from datetime import datetime, timezone


SEVERITY_LABELS = {
    "en": {"P0": "🔴 P0 - Critical", "P1": "🟠 P1 - High", "P2": "🟡 P2 - Medium", "P3": "🔵 P3 - Low", "P4": "⚪ P4 - Informational"},
    "es": {"P0": "🔴 P0 - Crítica", "P1": "🟠 P1 - Alta", "P2": "🟡 P2 - Media", "P3": "🔵 P3 - Baja", "P4": "⚪ P4 - Informativa"},
}
PRIORITY_LABELS = {
    "en": {"HIGH": "🔴 HIGH", "MEDIUM": "🟡 MEDIUM", "LOW": "🟢 LOW"},
    "es": {"HIGH": "🔴 ALTA", "MEDIUM": "🟡 MEDIA", "LOW": "🟢 BAJA"},
}
TIMELINE_ICONS = {"alert": "🚨", "action": "⚡", "escalation": "📣", "resolution": "✅", "detection": "🔍"}

HEADINGS = {
    "en": {
        "severity": "Severity",
        "generated": "Generated",
        "source": "Source",
        "executive_summary": "Executive Summary",
        "timeline": "Timeline",
        "time": "Time",
        "event": "Event",
        "type": "Type",
        "root_cause": "Root Cause Analysis",
        "impact": "Impact",
        "users_affected": "Users Affected",
        "duration": "Duration",
        "services_affected": "Services Affected",
        "revenue_impact": "Revenue Impact",
        "actions_taken": "Actions Taken During Incident",
        "action_items": "Action Items",
        "owner": "Owner",
        "lessons_learned": "Lessons Learned",
        "monitoring_recommendations": "Monitoring Recommendations",
    },
    "es": {
        "severity": "Severidad",
        "generated": "Generado",
        "source": "Fuente",
        "executive_summary": "Resumen Ejecutivo",
        "timeline": "Timeline",
        "time": "Hora",
        "event": "Evento",
        "type": "Tipo",
        "root_cause": "Análisis de Causa Raíz",
        "impact": "Impacto",
        "users_affected": "Usuarios Afectados",
        "duration": "Duración",
        "services_affected": "Servicios Afectados",
        "revenue_impact": "Impacto Económico",
        "actions_taken": "Acciones Durante el Incidente",
        "action_items": "Tareas de Seguimiento",
        "owner": "Responsable",
        "lessons_learned": "Lecciones Aprendidas",
        "monitoring_recommendations": "Recomendaciones de Monitoreo",
    },
}

DEFAULT_LANG = "en"


def generate_markdown(postmortem: dict, lang: str = DEFAULT_LANG) -> str:
    if lang not in HEADINGS:
        lang = DEFAULT_LANG

    h = HEADINGS[lang]
    severity = postmortem.get("severity", "P3")
    severity_label = SEVERITY_LABELS.get(lang, SEVERITY_LABELS["en"]).get(severity, severity)
    priority_labels = PRIORITY_LABELS.get(lang, PRIORITY_LABELS["en"])

    lines = [
        f"# 🔥 Postmortem: {postmortem.get('title', 'Untitled Incident')}",
        "",
        f"**{h['severity']}:** {severity_label}  ",
        f"**{h['generated']}:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}  ",
        f"**{h['source']}:** Postmortem.ai",
        "",
        "---",
        "",
        f"## 📋 {h['executive_summary']}",
        "",
        postmortem.get("summary", ""),
        "",
        "---",
        "",
        f"## 📅 {h['timeline']}",
        "",
        f"| {h['time']} | {h['event']} | {h['type']} |",
        "|------|-------|------|",
    ]

    for entry in postmortem.get("timeline", []):
        icon = TIMELINE_ICONS.get(entry.get("type", ""), "•")
        lines.append(f"| `{entry.get('time', '')}` | {entry.get('event', '')} | {icon} {entry.get('type', '').title()} |")

    lines += [
        "",
        "---",
        "",
        f"## 🔍 {h['root_cause']}",
        "",
        postmortem.get("root_cause", ""),
        "",
        "---",
        "",
        f"## 💥 {h['impact']}",
        "",
    ]

    impact = postmortem.get("impact", {})
    lines += [
        f"- **{h['users_affected']}:** {impact.get('users_affected', 'Unknown')}",
        f"- **{h['duration']}:** {impact.get('duration', 'Unknown')}",
        f"- **{h['services_affected']}:** {', '.join(impact.get('services_affected', []))}",
        f"- **{h['revenue_impact']}:** {impact.get('revenue_impact', 'Unknown')}",
        "",
        "---",
        "",
        f"## ⚡ {h['actions_taken']}",
        "",
    ]
    for action in postmortem.get("actions_taken", []):
        lines.append(f"- {action}")

    lines += [
        "",
        "---",
        "",
        f"## ✅ {h['action_items']}",
        "",
    ]
    for item in postmortem.get("action_items", []):
        priority_label = priority_labels.get(item.get("priority", "MEDIUM"), item.get("priority", ""))
        owner = item.get("owner", "TBD")
        owner_label = f"{h['owner']}: {owner}" if owner != "TBD" else f"{h['owner']}: TBD"
        lines.append(f"- **[{priority_label}]** {item.get('description', '')} *({owner_label})*")

    lines += [
        "",
        "---",
        "",
        f"## 📖 {h['lessons_learned']}",
        "",
    ]
    for i, lesson in enumerate(postmortem.get("lessons_learned", []), 1):
        lines.append(f"{i}. {lesson}")

    lines += [
        "",
        "---",
        "",
        f"## 📊 {h['monitoring_recommendations']}",
        "",
    ]
    for rec in postmortem.get("monitoring_recommendations", []):
        lines.append(f"- {rec}")

    lines += [
        "",
        "---",
        "",
        "*Generated by [Postmortem.ai](https://postmortem-ai.cubepath.app) — From chaotic logs to professional postmortems in seconds.*",
    ]

    return "\n".join(lines)