"""ISO 8601 times with offsets, plus a Riyadh-time display string."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

RIYADH = ZoneInfo("Asia/Riyadh")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.strip()
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def to_iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def riyadh_display(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(RIYADH).strftime("%a %d %b %Y, %H:%M (Riyadh)")


def time_fields(value: str | datetime | None, prefix: str) -> dict[str, str | None]:
    """Return {"<prefix>_at": iso, "<prefix>_riyadh": display}."""
    dt = parse_iso(value) if isinstance(value, str) or value is None else value
    return {f"{prefix}_at": to_iso(dt), f"{prefix}_riyadh": riyadh_display(dt)}


def days_from_now(days: int) -> datetime:
    return now_utc() + timedelta(days=days)
