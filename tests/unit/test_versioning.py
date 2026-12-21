from datetime import UTC, date, datetime

import pytest

from versioned_publisher.domain.versioning import (
    PeriodError,
    business_date,
    record_state,
    supersede,
)

TODAY = date(2026, 6, 15)


@pytest.mark.parametrize(
    "start,end,superseded,state",
    [
        (date(2026, 6, 15), None, False, "Live"),
        (date(2026, 1, 1), date(2026, 6, 15), False, "Live"),
        (date(2026, 6, 16), None, False, "Future"),
        (date(2026, 1, 1), date(2026, 6, 14), False, "Historical"),
        (date(2026, 1, 1), None, True, "Inactive"),
    ],
)
def test_states_on_the_boundary_days(start, end, superseded, state):
    assert record_state(start, end, superseded, TODAY) == state


def test_the_business_day_depends_on_the_time_zone():
    now = datetime(2026, 6, 15, 20, 0, tzinfo=UTC)
    assert business_date(now, "UTC") == date(2026, 6, 15)
    assert business_date(now, "Asia/Kolkata") == date(2026, 6, 16)
    with pytest.raises(ValueError):
        business_date(datetime(2026, 6, 15), "UTC")


def test_supersede_closes_earlier_and_retires_covered_versions():
    existing = [(1, date(2026, 1, 1), None)]
    assert supersede(date(2026, 3, 1), None, existing) == [(1, "close", date(2026, 2, 28))]
    assert supersede(date(2026, 1, 1), None, existing) == [(1, "retire", None)]
    assert supersede(date(2025, 1, 1), date(2025, 12, 31), existing) == []


@pytest.mark.parametrize("start", [date(2026, 1, 1), date(2026, 3, 15)])
def test_supersede_refuses_to_lose_the_tail_of_a_period(start):
    with pytest.raises(PeriodError):
        supersede(date(2026, 3, 1), date(2026, 3, 31), [(1, start, None)])
