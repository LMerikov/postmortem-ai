"""Hora de creación del postmortem en la zona del usuario, para el PDF y el Markdown.

La zona sale, por orden:
1. `utc_offset`: el desfase en minutos que calcula el navegador para ese instante. El navegador
   trae datos de zonas horarias al día; el paquete `tzdata` del servidor puede quedarse atrás
   (con tzdata 2024.2, America/Coyhaique no existe y America/Asuncion da −04 en vez de −03).
2. `timezone_name`: el nombre IANA de la zona ("America/Santiago"), para clientes que no envían
   el desfase.
3. UTC.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Pacific/Kiritimati es +14:00 y ninguna zona baja de −12:00.
MAX_OFFSET_MINUTES = 14 * 60
_MAX_ZONE_NAME = 64


def _instant(created_at) -> datetime:
    """El instante de creación en UTC, o el actual si no hay uno válido."""
    if isinstance(created_at, str) and created_at:
        try:
            dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _offset_zone(utc_offset):
    if isinstance(utc_offset, bool) or not isinstance(utc_offset, int):
        return None
    if abs(utc_offset) > MAX_OFFSET_MINUTES:
        return None
    return timezone(timedelta(minutes=utc_offset))


def _named_zone(timezone_name):
    if not isinstance(timezone_name, str) or not timezone_name or len(timezone_name) > _MAX_ZONE_NAME:
        return None
    try:
        return ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def format_created_at(created_at: str | None = None, timezone_name: str = "UTC", utc_offset=None) -> str:
    """"2026-07-03 21:30 (UTC-04:00)", o "2026-07-04 01:30 UTC" si no hay una zona válida."""
    instant = _instant(created_at)
    zone = _offset_zone(utc_offset) or _named_zone(timezone_name)
    if zone is None:
        return instant.strftime("%Y-%m-%d %H:%M") + " UTC"
    local = instant.astimezone(zone)
    minutes = int(local.utcoffset().total_seconds() // 60)
    sign = "-" if minutes < 0 else "+"
    hours, rest = divmod(abs(minutes), 60)
    return local.strftime("%Y-%m-%d %H:%M") + f" (UTC{sign}{hours:02d}:{rest:02d})"
