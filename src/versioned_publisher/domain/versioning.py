"""Record state is worked out from dates whenever it is asked for; it is never stored."""

from datetime import date, datetime, timedelta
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


def _ends_after(first: date | None, second: date | None) -> bool:
    """True when period end `first` is later than `second`; None means open ended."""
    return second is not None and (first is None or first > second)


def supersede(new_from: date, new_until: date | None, existing: list) -> list[tuple]:
    """Decide what approving a new period does to the approved ones.

    `existing` holds (id, valid_from, valid_until). Returns (id, "close", last_day) for a version the
    new one takes over from, or (id, "retire", None) for one it replaces completely.
    """
    changes = []
    for version_id, start, end in existing:
        overlaps = (new_until is None or start <= new_until) and (end is None or end >= new_from)
        if not overlaps:
            continue
        if _ends_after(end, new_until):
            raise PeriodError(f"version {version_id} continues past the new end date; extend the new period")
        if start < new_from:
            changes.append((version_id, "close", new_from - timedelta(days=1)))
        else:
            changes.append((version_id, "retire", None))
    return changes
