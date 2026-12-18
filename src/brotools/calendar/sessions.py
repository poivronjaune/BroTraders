"""Regular US equity sessions, using the NYSE calendar for M2."""

from datetime import date
from functools import lru_cache
from zoneinfo import ZoneInfo

from exchange_calendars import get_calendar
from pydantic import AwareDatetime, BaseModel, ConfigDict

from .clock import Clock

NEW_YORK = ZoneInfo("America/New_York")


class RegularSession(BaseModel):
    model_config = ConfigDict(frozen=True)

    trading_date: date
    as_of: AwareDatetime
    opens_at: AwareDatetime | None = None
    closes_at: AwareDatetime | None = None
    block_reason: str | None = None


@lru_cache(maxsize=4)
def _us_equity_calendar(year: int):
    return get_calendar("XNYS", start=f"{year}-01-01", end=f"{year}-12-31")


def us_regular_session(clock: Clock) -> RegularSession:
    """Report the scheduled session for today's New York date."""
    now = clock.now()
    day = now.astimezone(NEW_YORK).date()
    calendar = _us_equity_calendar(day.year)
    # The first and last days of a year need not be exchange sessions.
    if day.isoformat() not in calendar.sessions:
        return RegularSession(
            trading_date=day, as_of=now, block_reason="No US regular session today",
        )
    opens = calendar.session_open(day.isoformat()).to_pydatetime()
    closes = calendar.session_close(day.isoformat()).to_pydatetime()
    return RegularSession(
        trading_date=day, as_of=now, opens_at=opens, closes_at=closes,
        block_reason=None if opens <= now < closes else "Outside the US regular session",
    )
