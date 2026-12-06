from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def format_created_at(created_at: str | None, timezone_name: str = "UTC") -> str:
    """Formatea el timestamp de BD a la hora local del usuario."""
    dt_utc = None
    if created_at:
        try:
            dt_utc = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            if dt_utc.tzinfo is None:
                dt_utc = dt_utc.replace(tzinfo=timezone.utc)
            else:
                dt_utc = dt_utc.astimezone(timezone.utc)
        except (ValueError, AttributeError):
            pass

    if dt_utc is None:
        dt_utc = datetime.now(timezone.utc)

    try:
        user_tz = ZoneInfo(timezone_name)
        dt_local = dt_utc.astimezone(user_tz)
        offset_str = dt_local.strftime("%z")
        offset_fmt = f"UTC{offset_str[:3]}:{offset_str[3:]}"
        return dt_local.strftime("%Y-%m-%d %H:%M") + f" ({offset_fmt})"
    except (ZoneInfoNotFoundError, TypeError, ValueError):
        return dt_utc.strftime("%Y-%m-%d %H:%M") + " UTC"
