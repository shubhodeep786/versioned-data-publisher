"""Record state is worked out from dates whenever it is asked for; it is never stored."""

from datetime import date, datetime
from zoneinfo import ZoneInfo


class PeriodError(ValueError):
    """The new period cannot be fitted into the history without losing part of it."""


def business_date(now: datetime, zone: str) -> date:
    if now.tzinfo is None:
        raise ValueError("now must include a time zone")
    return now.astimezone(ZoneInfo(zone)).date()


def record_state(valid_from: date, valid_until: date | None, superseded: bool, today: date) -> str:
    """State of an approved version. Both dates are inclusive."""
    if superseded:
        return "Inactive"
    if valid_from > today:
        return "Future"
    if valid_until is not None and valid_until < today:
        return "Historical"
    return "Live"
