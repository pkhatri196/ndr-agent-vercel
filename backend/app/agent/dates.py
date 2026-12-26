"""Re-attempt date rules: today .. today+3 (IST), never Sunday."""
from __future__ import annotations

from datetime import date, timedelta

MAX_DAYS_AHEAD = 3


def is_valid(d: date, today: date) -> bool:
    return today <= d <= today + timedelta(days=MAX_DAYS_AHEAD) and d.weekday() != 6


def valid_days(today: date) -> list[date]:
    return [today + timedelta(days=i) for i in range(MAX_DAYS_AHEAD + 1) if is_valid(today + timedelta(days=i), today)]


def nearest_valid(d: date, today: date) -> date | None:
    """Closest allowed day to the one asked for (prefer later, then earlier)."""
    options = valid_days(today)
    if not options:
        return None
    later = [o for o in options if o >= d]
    return later[0] if later else options[-1]


def resolve(day_offset: int | None, weekday: int | None, explicit: date | None, today: date) -> date | None:
    if explicit is not None:
        return explicit
    if day_offset is not None:
        return today + timedelta(days=day_offset)
    if weekday is not None:
        delta = (weekday - today.weekday()) % 7
        return today + timedelta(days=delta)
    return None
