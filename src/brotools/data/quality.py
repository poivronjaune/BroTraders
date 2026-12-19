"""Read-only coverage queries for the canonical minute bars."""

import sqlite3
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path

from ..calendar.sessions import EXCHANGE_CALENDARS, NEW_YORK, session_hours
from .historical import _moment

DAY = timedelta(days=1)


def open_history(path: Path):
    """Open an existing historical database without creating or modifying it."""
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA cache_size = -32768")
    return closing(db)


def catalog(db: sqlite3.Connection) -> dict:
    groups: dict[str, list[str]] = {}
    first = last = None
    for row in db.execute("""
        SELECT exchange, ticker,
               (SELECT minute FROM bars WHERE series_id = series.id ORDER BY minute LIMIT 1) AS first,
               (SELECT minute FROM bars WHERE series_id = series.id ORDER BY minute DESC LIMIT 1) AS last
        FROM series ORDER BY exchange, ticker
    """):
        if row["first"] is not None:
            groups.setdefault(row["exchange"], []).append(row["ticker"])
            first = row["first"] if first is None else min(first, row["first"])
            last = row["last"] if last is None else max(last, row["last"])
    return {
        "groups": [
            {"exchange": exchange, "tickers": tickers, "calendar": EXCHANGE_CALENDARS.get(exchange)}
            for exchange, tickers in groups.items()
        ],
        "first_day": None if first is None else _moment(first).astimezone(NEW_YORK).date(),
        "last_day": None if last is None else _moment(last).astimezone(NEW_YORK).date(),
    }


def _minute(moment: datetime) -> int:
    return int(moment.timestamp()) // 60


def coverage(db: sqlite3.Connection, start: date, end: date, exchange: str, ticker: str) -> dict:
    count_days = (end - start).days + 1
    if not 1 <= count_days <= 31 or end == date.max:
        raise ValueError("Select a date range of 1 to 31 days.")
    groups = db.execute("""
        SELECT exchange, count(*) AS count FROM series
        WHERE (:exchange = '' OR exchange = :exchange) AND (:ticker = '' OR ticker = :ticker)
          AND EXISTS (SELECT 1 FROM bars WHERE series_id = series.id)
        GROUP BY exchange ORDER BY exchange
    """, {"exchange": exchange, "ticker": ticker}).fetchall()
    days, totals = [], {}
    for offset in range(count_days):
        day = start + DAY * offset
        first = _minute(datetime.combine(day, time.min, NEW_YORK))
        last = _minute(datetime.combine(day + DAY, time.min, NEW_YORK))
        for group, series_count in groups:
            known = group in EXCHANGE_CALENDARS
            hours = session_hours(group, day) if known else None
            opens, closes = map(_minute, hours) if hours else (first, first)
            counts = db.execute("""
                SELECT count(*) FILTER (WHERE total > 0),
                       count(*) FILTER (WHERE regular > 0), coalesce(sum(total), 0),
                       coalesce(sum(regular), 0)
                FROM (
                    SELECT count(b.minute) AS total,
                           count(b.minute) FILTER (WHERE b.minute >= :opens AND b.minute < :closes) AS regular
                    FROM series AS s LEFT JOIN bars AS b
                         ON b.series_id = s.id AND b.minute >= :first AND b.minute < :last
                    WHERE s.exchange = :group AND (:ticker = '' OR s.ticker = :ticker)
                    GROUP BY s.id
                )
            """, {"opens": opens, "closes": closes, "first": first, "last": last,
                  "group": group, "ticker": ticker}).fetchone()
            observed_series, regular_series, observed, regular = counts
            row = {
                "exchange": group, "day": day, "session": (
                    "unknown" if not known else "closed" if hours is None else "regular"
                ),
                "series": series_count, "observed_series": observed_series,
                "observed": observed, "regular": regular if known else None,
                "expected": (closes - opens) * series_count if known else None,
                "missing_sessions": series_count - regular_series if hours else (0 if known else None),
                "outside_session": observed - regular if known else None,
                "opens_at": hours[0] if hours else None, "closes_at": hours[1] if hours else None,
            }
            row["missing"] = row["expected"] - regular if known else None
            if ticker and hours:
                row["gaps"] = _gaps(db, group, ticker, opens, closes)
            days.append(row)
            fields = ("observed", "regular", "expected", "missing", "missing_sessions", "outside_session")
            total = totals.setdefault(group, {"exchange": group, "series": series_count, **dict.fromkeys(fields)})
            for field in fields:
                if row[field] is not None:
                    total[field] = (total[field] or 0) + row[field]
    return {"start": start, "end": end, "ticker": ticker or None, "days": days, "totals": list(totals.values())}


def _gaps(db: sqlite3.Connection, exchange: str, ticker: str, opens: int, closes: int) -> list[dict]:
    rows = db.execute("""
        SELECT minute FROM series JOIN bars ON bars.series_id = series.id
        WHERE exchange = ? AND ticker = ? AND minute >= ? AND minute < ? ORDER BY minute
    """, (exchange, ticker, opens, closes))
    gaps = []
    next_minute = opens
    for (minute,) in rows:
        if minute > next_minute:
            gaps.append({"start": _moment(next_minute), "end": _moment(minute), "minutes": minute - next_minute})
        next_minute = minute + 1
    if next_minute < closes:
        gaps.append({"start": _moment(next_minute), "end": _moment(closes), "minutes": closes - next_minute})
    return gaps
