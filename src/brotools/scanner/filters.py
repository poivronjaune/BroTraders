"""Compute scan measurements without a broker, wall clock or I/O."""

from datetime import date, datetime, timedelta
from decimal import Decimal

from ..broker.market_data import EquityQuote, QuoteMode, TradeHistory
from .models import DataStatus, Measurement, ScanOutcome, ScanProfile


def quote_measurements(
    quote: EquityQuote, as_of: datetime, max_age: timedelta,
) -> tuple[Measurement, Measurement]:
    mode_status = {
        QuoteMode.DELAYED: DataStatus.DELAYED, QuoteMode.FROZEN: DataStatus.FROZEN,
        QuoteMode.UNKNOWN: DataStatus.UNKNOWN,
    }
    received_at = [side.received_at for side in (quote.bid, quote.ask) if side is not None]
    metadata = {"as_of": min(received_at, default=None), "source": quote.source}
    bid, ask = quote.bid, quote.ask
    if quote.mode in mode_status:
        unavailable = Measurement(
            status=mode_status[quote.mode], reason=f"Quote mode is {quote.mode.value}", **metadata,
        )
    elif bid is None or ask is None or bid.price <= 0 or bid.price > ask.price:
        unavailable = Measurement(
            status=DataStatus.MISSING, reason="No valid two-sided bid/ask quote", **metadata,
        )
    elif any(not timedelta(0) <= as_of - stamp <= max_age for stamp in received_at):
        unavailable = Measurement(
            status=DataStatus.STALE, reason="At least one quote side is outside the freshness window",
            **metadata,
        )
    else:
        midpoint = (bid.price + ask.price) / 2
        return (
            Measurement(status=DataStatus.AVAILABLE, value=midpoint, **metadata),
            Measurement(status=DataStatus.AVAILABLE, value=(ask.price - bid.price) / midpoint * 100, **metadata),
        )
    return unavailable, unavailable


def daily_measurements(
    history: TradeHistory, dates: tuple[date, ...],
) -> tuple[Measurement, Measurement]:
    metadata = {"as_of": history.received_at, "source": history.source}
    rows = {}
    duplicates = set()
    for row in history.bars:
        if row.starts_at in rows:
            duplicates.add(row.starts_at)
        rows[row.starts_at] = row
    previous = rows.get(dates[0])
    if dates[0] in duplicates or previous is None or previous.close is None or previous.close <= 0:
        close = Measurement(status=DataStatus.MISSING, reason="Previous session close is unavailable", **metadata)
    else:
        close = Measurement(status=DataStatus.AVAILABLE, value=previous.close, **metadata)
    volumes = [rows[day].volume for day in dates if day in rows and day not in duplicates]
    if len(volumes) != len(dates) or any(volume is None or volume < 0 for volume in volumes):
        average = Measurement(
            status=DataStatus.PARTIAL, reason="Daily volume does not cover every required session",
            **metadata,
        )
    else:
        total = sum(volume for volume in volumes if volume is not None)
        average = Measurement(status=DataStatus.AVAILABLE, value=total / Decimal(len(dates)), **metadata)
    return close, average


def premarket_measurement(history: TradeHistory, start: datetime, end: datetime) -> Measurement:
    metadata = {"as_of": history.received_at, "source": history.source}
    volumes = {}
    for row in history.bars:
        minute = row.starts_at
        if not isinstance(minute, datetime) or minute.utcoffset() is None or not start <= minute < end:
            continue
        if minute in volumes or minute.second or minute.microsecond or row.volume is None or row.volume < 0:
            return Measurement(status=DataStatus.PARTIAL, reason="Invalid pre-market minute data", **metadata)
        volumes[minute] = row.volume
    if len(volumes) != (end - start) // timedelta(minutes=1):
        return Measurement(
            status=DataStatus.PARTIAL, reason="Pre-market coverage is incomplete; missing minutes are not zero",
            **metadata,
        )
    return Measurement(status=DataStatus.AVAILABLE, value=sum(volumes.values()), **metadata)


def gap_measurement(price: Measurement, close: Measurement) -> Measurement:
    if price.value is None:
        return price
    if close.value is None:
        return close
    return Measurement(
        status=DataStatus.AVAILABLE, value=(price.value / close.value - 1) * 100,
        as_of=price.as_of, source="Bid/ask midpoint versus previous regular-session close",
    )


def evaluate(
    profile: ScanProfile, measurements: dict[str, Measurement],
) -> tuple[ScanOutcome, tuple[str, ...]]:
    checks = (
        ("price", profile.min_price, False),
        ("price", profile.max_price, True),
        ("gap_pct", profile.min_gap_pct, False),
        ("average_daily_volume", profile.min_average_daily_volume, False),
        ("premarket_volume", profile.min_premarket_volume, False),
        ("spread_pct", profile.max_spread_pct, True),
    )
    failures = []
    unavailable = {}
    for field, limit, maximum in checks:
        if limit is None:
            continue
        measured = measurements[field]
        if measured.status is not DataStatus.AVAILABLE or measured.value is None:
            unavailable[field] = f"{field}: {measured.reason or measured.status.value}"
        elif (maximum and measured.value > limit) or (not maximum and measured.value < limit):
            comparison = "above maximum" if maximum else "below minimum"
            failures.append(f"{field}: {measured.value} {comparison} {limit}")
    reasons = (*failures, *unavailable.values())
    if failures:
        return ScanOutcome.REJECTED, reasons
    if unavailable:
        return ScanOutcome.UNAVAILABLE, reasons
    return ScanOutcome.MATCHED, ()
