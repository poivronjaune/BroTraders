"""M2-T1 regular US market hours use New York time and the exchange schedule."""

from datetime import datetime

import pytest

from brotools.calendar import Clock
from brotools.calendar.sessions import us_regular_session


class FixedClock(Clock):
    def __init__(self, moment: str):
        self.moment = datetime.fromisoformat(moment)

    def now(self):
        return self.moment

    async def sleep_until(self, moment):
        raise NotImplementedError


@pytest.mark.parametrize(
    "moment, open_now, opens, closes",
    [
        ("2026-03-06T14:29:59Z", False, "14:30", "21:00"),
        ("2026-03-06T14:30:00Z", True, "14:30", "21:00"),
        ("2026-03-09T13:30:00Z", True, "13:30", "20:00"),
        ("2026-11-27T17:59:59Z", True, "14:30", "18:00"),
        ("2026-11-27T18:00:00Z", False, "14:30", "18:00"),
    ],
)
def test_regular_session_boundaries(moment, open_now, opens, closes):
    session = us_regular_session(FixedClock(moment))
    assert session.opens_at.strftime("%H:%M") == opens
    assert session.closes_at.strftime("%H:%M") == closes
    assert (session.block_reason is None) is open_now


@pytest.mark.parametrize("moment", ["2026-01-01T15:00:00Z", "2026-11-28T15:00:00Z"])
def test_holidays_and_weekends_have_no_session(moment):
    session = us_regular_session(FixedClock(moment))
    assert session.opens_at is session.closes_at is None
    assert session.block_reason == "No US regular session today"


def test_trading_date_is_new_york_date():
    session = us_regular_session(FixedClock("2026-11-27T02:00:00Z"))
    assert session.trading_date.isoformat() == "2026-11-26"  # US Thanksgiving
    assert session.opens_at is None
