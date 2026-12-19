"""Regular equity sessions for paper trading and historical market data."""

from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

from exchange_calendars import get_calendar
from pydantic import AwareDatetime, BaseModel, ConfigDict

from .clock import Clock

NEW_YORK = ZoneInfo("America/New_York")
EXCHANGE_CALENDARS = {
    "AMEX": "XNYS", "NASDAQ": "XNYS", "NYSE": "XNYS",
    "TSX": "XTSE", "TSXV": "XTSE",
}


class RegularSession(BaseModel):
    model_config = ConfigDict(frozen=True)

    trading_date: date
    as_of: AwareDatetime
    opens_at: AwareDatetime | None = None
    closes_at: AwareDatetime | None = None
    block_reason: str | None = None


@lru_cache(maxsize=16)
def _equity_calendar(name: str, year: int):
    return get_calendar(name, start=f"{year}-01-01", end=f"{year}-12-31")


def session_hours(exchange: str, day: date) -> tuple[datetime, datetime] | None:
    """Return the UTC regular-session bounds, or None on a non-session day."""
    calendar = _equity_calendar(EXCHANGE_CALENDARS[exchange], day.year)
    label = day.isoformat()
    if label not in calendar.sessions:
        return None
    return calendar.session_open(label).to_pydatetime(), calendar.session_close(label).to_pydatetime()


def us_regular_session(clock: Clock) -> RegularSession:
    """Report the scheduled session for today's New York date."""
    now = clock.now()
    day = now.astimezone(NEW_YORK).date()
    hours = session_hours("NYSE", day)
    if hours is None:
        return RegularSession(
            trading_date=day, as_of=now, block_reason="No US regular session today",
        )
    opens, closes = hours
    return RegularSession(
        trading_date=day, as_of=now, opens_at=opens, closes_at=closes,
        block_reason=None if opens <= now < closes else "Outside the US regular session",
    )
