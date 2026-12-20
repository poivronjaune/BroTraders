"""Qualify and evaluate watchlist listings using bounded read-only market data."""

from collections import OrderedDict
from datetime import date, datetime, time, timedelta
from typing import Protocol

from ..broker import BrokerError, Instrument
from ..broker.market_data import EquityQuote, TradeHistory
from ..calendar import Clock
from ..calendar.sessions import NEW_YORK, session_hours
from ..risk.instruments import listing_block_reason
from .filters import daily_measurements, evaluate, gap_measurement, premarket_measurement, quote_measurements
from .models import (
    CandidateResult, DataStatus, Measurement, ScanOutcome, ScanProfile, ScanResult, WatchlistEntry,
)

MAX_HISTORY_CACHE = 128


class ScanData(Protocol):
    async def find_instruments(self, symbol: str) -> list[Instrument]: ...

    async def scan_quote(self, instrument: Instrument) -> EquityQuote: ...

    async def scan_history(
        self, instrument: Instrument, end_at: datetime, days: int, *, daily: bool,
    ) -> TradeHistory: ...


def previous_sessions(day: date, count: int) -> tuple[date, ...]:
    sessions = []
    for days_ago in range(1, 3 * count + 15):
        prior = day - timedelta(days=days_ago)
        if session_hours("NYSE", prior) is not None:
            sessions.append(prior)
            if len(sessions) == count:
                return tuple(sessions)
    raise ValueError(f"Could not establish {count} previous US regular sessions for {day}")


def _scope_reason(instrument: Instrument) -> str | None:
    return listing_block_reason(instrument) or (
        None if instrument.currency == "USD" else "Only USD listings are supported"
    )


def _qualify(
    entry: WatchlistEntry, listings: list[Instrument],
) -> tuple[Instrument | None, str]:
    selected = [row for row in listings if entry.broker_id is None or row.broker_id == entry.broker_id]
    eligible = [row for row in selected if _scope_reason(row) is None]
    if len(eligible) == 1:
        return eligible[0], ""
    if eligible:
        choices = ", ".join(f"{row.exchange} ({row.broker_id})" for row in eligible)
        return None, f"Ambiguous symbol; select an exact contract ID: {choices}"
    if len(selected) == 1:
        return selected[0], _scope_reason(selected[0]) or ""
    return None, "No qualified US stock or ETF listing matches this watchlist entry"


def _missing(reason: str) -> Measurement:
    return Measurement(status=DataStatus.MISSING, reason=reason)


class WatchlistScanner:
    def __init__(self, data: ScanData, clock: Clock):
        self._data = data
        self._clock = clock
        self._history_cache: OrderedDict[tuple, TradeHistory] = OrderedDict()

    async def run(self, profile: ScanProfile) -> ScanResult:
        started_at = self._clock.now()
        results = []
        lookups: dict[str, list[Instrument]] = {}
        seen_entries = set()
        seen_contracts = set()
        for entry in profile.watchlist:
            if entry in seen_entries:
                continue
            seen_entries.add(entry)
            instrument, outcome, reason = await self._select(profile, entry, lookups)
            if instrument is not None and instrument.broker_id:
                if instrument.broker_id in seen_contracts:
                    continue
                seen_contracts.add(instrument.broker_id)
            if outcome is None:
                assert instrument is not None
                measurements = await self._measure(profile, instrument, started_at)
                outcome, reasons = evaluate(profile, measurements)
            else:
                measurements, reasons = {}, (reason,)
            results.append(CandidateResult(
                requested=entry, instrument=instrument, outcome=outcome,
                measurements=measurements, reasons=reasons,
            ))
        return ScanResult(
            started_at=started_at, completed_at=self._clock.now(), candidates=tuple(results),
        )

    async def _select(
        self, profile: ScanProfile, entry: WatchlistEntry, lookups: dict[str, list[Instrument]],
    ) -> tuple[Instrument | None, ScanOutcome | None, str]:
        if entry.symbol in profile.excluded_symbols or entry.broker_id in profile.excluded_contracts:
            return None, ScanOutcome.REJECTED, "Excluded by the scan profile"
        try:
            if entry.symbol not in lookups:
                lookups[entry.symbol] = await self._data.find_instruments(entry.symbol)
        except BrokerError as error:
            return None, ScanOutcome.UNAVAILABLE, str(error)
        instrument, reason = _qualify(entry, lookups[entry.symbol])
        if instrument is None:
            return None, ScanOutcome.UNAVAILABLE, reason
        if reason:
            return instrument, ScanOutcome.REJECTED, reason
        if instrument.symbol.upper() in profile.excluded_symbols or instrument.broker_id in profile.excluded_contracts:
            return instrument, ScanOutcome.REJECTED, "Excluded by the scan profile"
        if profile.instrument_kind is not None and instrument.kind is not profile.instrument_kind:
            return instrument, ScanOutcome.REJECTED, f"Profile requires {profile.instrument_kind.value}"
        return instrument, None, ""

    async def _measure(
        self, profile: ScanProfile, instrument: Instrument, cutoff: datetime,
    ) -> dict[str, Measurement]:
        trading_day = cutoff.astimezone(NEW_YORK).date()
        measurements = {}
        if profile.min_gap_pct is not None or profile.min_average_daily_volume is not None:
            count = profile.average_daily_sessions if profile.min_average_daily_volume is not None else 1
            dates = previous_sessions(trading_day, count)
            hours = session_hours("NYSE", dates[0])
            assert hours is not None
            end_at = hours[1] + timedelta(seconds=1)
            days = (dates[0] - dates[-1]).days + 2
            try:
                history = await self._history(instrument, end_at, days, daily=True)
                close, average = daily_measurements(history, dates)
            except BrokerError as error:
                close = average = _missing(str(error))
            measurements.update(previous_close=close, average_daily_volume=average)
        if profile.min_premarket_volume is not None:
            measurements["premarket_volume"] = await self._premarket(instrument, cutoff, trading_day)
        try:
            quote = await self._data.scan_quote(instrument)
            price, spread = quote_measurements(
                quote, self._clock.now(), timedelta(seconds=profile.max_quote_age_seconds),
            )
        except BrokerError as error:
            price = spread = _missing(str(error))
        measurements.update(price=price, spread_pct=spread)
        if profile.min_gap_pct is not None:
            measurements["gap_pct"] = gap_measurement(price, measurements["previous_close"])
        return measurements

    async def _premarket(self, instrument: Instrument, cutoff: datetime, day: date) -> Measurement:
        hours = session_hours("NYSE", day)
        start = datetime.combine(day, time(4), NEW_YORK)
        if hours is None:
            return _missing("No regular US market session on this date")
        end = min(hours[0], cutoff.replace(second=0, microsecond=0))
        if end <= start:
            return _missing("No completed pre-market minute yet")
        try:
            history = await self._history(instrument, end, 1, daily=False)
        except BrokerError as error:
            return _missing(str(error))
        return premarket_measurement(history, start, end)

    async def _history(
        self, instrument: Instrument, end_at: datetime, days: int, *, daily: bool,
    ) -> TradeHistory:
        key = (instrument.broker_id, end_at, days, daily)
        history = self._history_cache.get(key)
        max_age = timedelta(minutes=15 if daily else 1)
        if history is not None and timedelta(0) <= self._clock.now() - history.received_at <= max_age:
            self._history_cache.move_to_end(key)
            return history
        history = await self._data.scan_history(instrument, end_at, days, daily=daily)
        self._history_cache[key] = history
        self._history_cache.move_to_end(key)
        if len(self._history_cache) > MAX_HISTORY_CACHE:
            self._history_cache.popitem(last=False)
        return history
