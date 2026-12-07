from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
CLOCK = re.compile(r"[0-9]{2}:[0-9]{2}")
ZONE = re.compile(r"(?:UTC|[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)+)")


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def parse_timing(days: object, local_time: object, timezone_name: object, repeat_days: object) -> tuple[list[str], str, str, int | None]:
    if not isinstance(days, list) or not 1 <= len(days) <= 64:
        raise ValueError("invalid_days")
    if not isinstance(local_time, str) or not CLOCK.fullmatch(local_time):
        raise ValueError("invalid_time")
    if not isinstance(timezone_name, str) or len(timezone_name) > 64 or not ZONE.fullmatch(timezone_name):
        raise ValueError("invalid_timezone")
    if repeat_days is not None and (type(repeat_days) is not int or not 1 <= repeat_days <= 366):
        raise ValueError("invalid_repeat")
    try:
        time.fromisoformat(local_time)
    except ValueError:
        raise ValueError("invalid_time") from None
    try:
        ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        raise ValueError("invalid_timezone") from None
    if not all(isinstance(day, str) and DAY.fullmatch(day) for day in days):
        raise ValueError("invalid_days")
    try:
        selected = sorted({date.fromisoformat(day) for day in days})
    except ValueError:
        raise ValueError("invalid_days") from None
    if selected[0].year < 2020 or selected[-1].year > 2100:
        raise ValueError("invalid_days")
    return [day.isoformat() for day in selected], local_time, timezone_name, repeat_days


def next_occurrence(
    days: list[str], local_time: str, timezone_name: str, repeat_days: int | None, after: datetime,
) -> datetime | None:
    after = as_utc(after)
    zone = ZoneInfo(timezone_name)
    local_day = after.astimezone(zone).date()
    clock = time.fromisoformat(local_time)
    candidates = []
    for day in days:
        anchor = date.fromisoformat(day)
        if repeat_days is None:
            candidate = datetime.combine(anchor, clock, zone).astimezone(timezone.utc)
        else:
            interval = timedelta(days=repeat_days)
            cycles = max(0, (local_day - anchor).days // repeat_days)
            candidate_day = anchor + cycles * interval
            candidate = datetime.combine(candidate_day, clock, zone).astimezone(timezone.utc)
            if candidate <= after:
                candidate = datetime.combine(candidate_day + interval, clock, zone).astimezone(timezone.utc)
        if candidate > after:
            candidates.append(candidate)
    return min(candidates, default=None)
