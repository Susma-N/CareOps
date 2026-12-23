# app/core/timezone_utils.py
"""
Consistent UTC storage + workspace-timezone conversion utilities.
Uses stdlib zoneinfo (backed by tzdata on Windows) so DST transitions are respected.
"""
from datetime import date as dt_date, datetime, time as dt_time, timedelta, timezone
from typing import Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def get_workspace_tz(tz_name: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo((tz_name or "UTC").strip())
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def utc_now_naive() -> datetime:
    """Canonical naive UTC timestamp for DB storage across SQLite and PostgreSQL TIMESTAMP."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def local_to_utc_naive(local_dt: datetime, tz_name: Optional[str]) -> datetime:
    """Interpret a naive wall-clock datetime in workspace TZ and convert to naive UTC."""
    tz = get_workspace_tz(tz_name)
    if local_dt.tzinfo is not None:
        return local_dt.astimezone(timezone.utc).replace(tzinfo=None)
    aware = local_dt.replace(tzinfo=tz)
    return aware.astimezone(timezone.utc).replace(tzinfo=None)


def utc_to_local(utc_dt: datetime, tz_name: Optional[str]) -> datetime:
    """Convert a naive or aware UTC datetime to an aware datetime in workspace TZ."""
    tz = get_workspace_tz(tz_name)
    if utc_dt.tzinfo is None:
        aware_utc = utc_dt.replace(tzinfo=timezone.utc)
    else:
        aware_utc = utc_dt.astimezone(timezone.utc)
    return aware_utc.astimezone(tz)


def utc_to_local_iso(utc_dt: Optional[datetime], tz_name: Optional[str]) -> Optional[str]:
    if utc_dt is None:
        return None
    return utc_to_local(utc_dt, tz_name).isoformat()


def workspace_today(tz_name: Optional[str]) -> dt_date:
    return datetime.now(get_workspace_tz(tz_name)).date()


def workspace_day_bounds_utc(target_date: dt_date, tz_name: Optional[str]) -> Tuple[datetime, datetime]:
    """
    Return exact naive UTC [start, end) covering local calendar date `target_date` in `tz_name`.
    Correctly produces 23-hour / 25-hour spans on DST transition days.
    """
    tz = get_workspace_tz(tz_name)
    local_start = datetime.combine(target_date, dt_time.min, tzinfo=tz)
    local_end = datetime.combine(target_date + timedelta(days=1), dt_time.min, tzinfo=tz)
    return (
        local_start.astimezone(timezone.utc).replace(tzinfo=None),
        local_end.astimezone(timezone.utc).replace(tzinfo=None),
    )
