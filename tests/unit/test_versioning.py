from datetime import UTC, date, datetime

import pytest

from versioned_publisher.domain.versioning import business_date, record_state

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
