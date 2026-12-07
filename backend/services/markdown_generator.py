from services.export_labels import (
    REPO_URL, event_type_name, labels_for, localize_fixed_phrases, owner_name, priority_name, severity_name, value_or_no_data,
)
from services.export_time import format_created_at
from services.postmortem_shape import normalize_postmortem


# Los mismos colores que la app y el PDF: rojo, amarillo, azul, blanco y gris.
# No hay emoji gris: ⚫ hace de gris; la palabra siempre va al lado.
SEVERITY_ICONS = {"P0": "🔴", "P1": "🟡", "P2": "🔵", "P3": "⚪", "P4": "⚫"}
PRIORITY_ICONS = {"HIGH": "🔴", "MEDIUM": "🟡", "LOW": "⚫"}
TIMELINE_ICONS = {"alert": "🚨", "action": "⚡", "escalation": "📣", "resolution": "✅", "detection": "🔍"}


def generate_markdown(
    postmortem: dict, created_at: str | None = None, timezone_name: str = "UTC", utc_offset=None,
) -> str:
    """Markdown del postmortem, con los títulos en su idioma ("language", español por defecto)."""
    postmortem = localize_fixed_phrases(normalize_postmortem(postmortem))
    t = labels_for(postmortem)
    severity = postmortem.get("severity", "P3")
    severity_label = f"{SEVERITY_ICONS.get(severity, '')} {severity} - {severity_name(severity, t)}".strip()

    lines = [
        f"# 🔥 Postmortem: {postmortem.get('title') or t['untitled']}",
        "",
        f"**{t['severity_label']}:** {severity_label}  ",
        f"**{t['generated']}:** {format_created_at(created_at, timezone_name, utc_offset)}  ",
        f"**{t['source']}:** Postmortem.ai",
        "",
        "---",
        "",
        f"## 📋 {t['summary']}",
        "",
        postmortem.get("summary", ""),
        "",
        "---",
        "",
        f"## 📅 {t['timeline']}",
        "",
        f"| {t['time']} | {t['event']} | {t['type']} |",
        "|------|--------|------|",
    ]

    for entry in postmortem.get("timeline", []):
        event_type = str(entry.get("type") or "").lower()
        icon = TIMELINE_ICONS.get(event_type, "•")
        lines.append(
            f"| `{entry.get('time', '')}` | {entry.get('event', '')} | {icon} {event_type_name(event_type, t)} |"
        )

    lines += [
        "",
        "---",
        "",
        f"## 🔍 {t['root_cause']}",
        "",
        postmortem.get("root_cause", ""),
        "",
        "---",
        "",
        f"## 💥 {t['impact']}",
        "",
    ]

    impact = postmortem.get("impact", {})
    lines += [
        f"- **{t['users_affected']}:** {value_or_no_data(impact.get('users_affected'), t)}",
        f"- **{t['duration']}:** {value_or_no_data(impact.get('duration'), t)}",
        f"- **{t['services']}:** {value_or_no_data(impact.get('services_affected'), t)}",
        f"- **{t['revenue']}:** {value_or_no_data(impact.get('revenue_impact'), t)}",
        "",
        "---",
        "",
        f"## ⚡ {t['actions_taken']}",
        "",
    ]
    for action in postmortem.get("actions_taken", []):
        lines.append(f"- {action}")

    lines += [
        "",
        "---",
        "",
        f"## ✅ {t['action_items']}",
        "",
    ]
    for item in postmortem.get("action_items", []):
        priority = str(item.get("priority", "MEDIUM")).upper()
        priority_label = f"{PRIORITY_ICONS.get(priority, '')} {priority_name(priority, t).upper()}".strip()
        lines.append(
            f"- **[{priority_label}]** {item.get('description', '')} "
            f"*({t['owner']}: {owner_name(item.get('owner'), t)})*"
        )

    lines += [
        "",
        "---",
        "",
        f"## 📖 {t['lessons']}",
        "",
    ]
    for i, lesson in enumerate(postmortem.get("lessons_learned", []), 1):
        lines.append(f"{i}. {lesson}")

    lines += [
        "",
        "---",
        "",
        f"## 📊 {t['monitoring']}",
        "",
    ]
    for rec in postmortem.get("monitoring_recommendations", []):
        lines.append(f"- {rec}")

    lines += [
        "",
        "---",
        "",
        "*" + t["footer"].format(brand=f"[Postmortem.ai]({REPO_URL})") + "*",
    ]

    return "\n".join(lines)
