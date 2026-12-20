import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from brotools.broker import BrokerError, Instrument, InstrumentKind
from brotools.broker.market_data import EquityQuote, QuoteMode, QuoteSide, TradeBar, TradeHistory
from brotools.calendar import SimulatedClock
from brotools.scanner.filters import daily_measurements, premarket_measurement, quote_measurements
from brotools.scanner.models import DataStatus, ScanOutcome, ScanProfile
from brotools.scanner.service import WatchlistScanner, previous_sessions

NOW = datetime(2026, 7, 6, 8, 2, tzinfo=UTC)
THURSDAY = date(2026, 7, 2)
STOCK = Instrument(symbol="AAPL", currency="USD", kind=InstrumentKind.STOCK, exchange="NASDAQ", broker_id="1")
ETF = Instrument(symbol="SPY", currency="USD", kind=InstrumentKind.ETF, exchange="ARCA", broker_id="2")


def profile(*symbols, **criteria):
    return ScanProfile(watchlist=[{"symbol": symbol} for symbol in symbols], **criteria)


class Data:
    def __init__(self, listings):
        self.listings = listings
        self.history_calls = []
        self.quote_calls = []

    async def find_instruments(self, symbol):
        return self.listings[symbol]

    async def scan_history(self, instrument, end_at, days, *, daily):
        self.history_calls.append((instrument.broker_id, end_at, days, daily))
        if daily:
            bars = (TradeBar(THURSDAY, Decimal("96"), Decimal(500_000)),)
        else:
            bars = (
                TradeBar(NOW - timedelta(minutes=2), Decimal(100), Decimal(0)),
                TradeBar(NOW - timedelta(minutes=1), Decimal(100), Decimal(100_000)),
                TradeBar(NOW, Decimal(100), Decimal(700_000)),  # Still forming.
            )
        return TradeHistory(bars, NOW, "fixture trade bars")

    async def scan_quote(self, instrument):
        self.quote_calls.append(instrument.broker_id)
        return EquityQuote(
            QuoteSide(Decimal("99.75"), NOW), QuoteSide(Decimal("100.25"), NOW),
            QuoteMode.LIVE, "fixture quote",
        )


def test_watchlist_measures_stock_and_etf_at_inclusive_filter_boundaries_and_caches_history():
    data = Data({"AAPL": [STOCK], "SPY": [ETF]})
    scanner = WatchlistScanner(data, SimulatedClock(NOW))
    scan_profile = profile(
        " aapl ", "SPY", "AAPL", min_price="100", max_price="100", min_gap_pct="4",
        max_spread_pct="0.5", min_average_daily_volume="500000", average_daily_sessions=1,
        min_premarket_volume="100000",
    )
    first = asyncio.run(scanner.run(scan_profile))
    second = asyncio.run(scanner.run(scan_profile))

    assert first == second
    assert len(data.history_calls) == 4  # Daily and pre-market once for each listing.
    assert data.quote_calls == ["1", "2", "1", "2"]
    assert previous_sessions(NOW.date(), 1) == (THURSDAY,)  # July 3 is a market holiday.
    for candidate in first.candidates:
        assert candidate.outcome is ScanOutcome.MATCHED
        assert candidate.measurements["price"].value == Decimal(100)
        assert candidate.measurements["spread_pct"].value == Decimal("0.5")
        assert candidate.measurements["premarket_volume"].value == Decimal(100_000)
        assert candidate.measurements["gap_pct"].value > Decimal(4)


def test_watchlist_requires_exact_identity_and_applies_exclusions_and_instrument_type():
    cross_listed = STOCK.model_copy(update={"broker_id": "3", "exchange": "NYSE"})
    canadian = STOCK.model_copy(update={"broker_id": "4", "exchange": "TSE", "currency": "CAD"})
    data = Data({"AAPL": [STOCK, cross_listed, canadian], "SPY": [ETF]})
    scan_profile = ScanProfile(
        watchlist=[
            {"symbol": "AAPL"}, {"symbol": "AAPL", "broker_id": "3"}, {"symbol": "AAPL", "broker_id": "4"},
            {"symbol": "SPY"}, {"symbol": "MSFT"},
        ],
        instrument_kind="stock", excluded_symbols=[" msft "],
    )
    result = asyncio.run(WatchlistScanner(data, SimulatedClock(NOW)).run(scan_profile))
    ambiguous, match, unsupported, wrong_kind, excluded = result.candidates
    assert ambiguous.outcome is ScanOutcome.UNAVAILABLE
    assert "Ambiguous" in ambiguous.reasons[0]
    assert match.outcome is ScanOutcome.MATCHED and match.instrument == cross_listed
    assert "primary listing" in unsupported.reasons[0]
    assert wrong_kind.reasons == ("Profile requires stock",)
    assert excluded.reasons == ("Excluded by the scan profile",)
    assert data.quote_calls == ["3"] and not data.history_calls


def test_unavailable_required_measurement_does_not_pass_or_block_other_candidates():
    class MissingStockQuote(Data):
        async def scan_quote(self, instrument):
            if instrument == STOCK:
                raise BrokerError("Missing market-data subscription")
            return await super().scan_quote(instrument)

    data = MissingStockQuote({"AAPL": [STOCK], "SPY": [ETF]})
    result = asyncio.run(WatchlistScanner(data, SimulatedClock(NOW)).run(
        profile("AAPL", "SPY", min_price=100, max_spread_pct="0.4"),
    ))
    unavailable, rejected = result.candidates
    assert unavailable.outcome is ScanOutcome.UNAVAILABLE
    assert "subscription" in unavailable.reasons[0]
    assert rejected.outcome is ScanOutcome.REJECTED
    assert "spread_pct" in rejected.reasons[0]


@pytest.mark.parametrize(("mode", "bid", "age", "expected"), [
    (QuoteMode.LIVE, 101, 0, DataStatus.MISSING),
    (QuoteMode.LIVE, 99, 16, DataStatus.STALE),
    (QuoteMode.LIVE, 99, -1, DataStatus.STALE),
    (QuoteMode.DELAYED, 99, 0, DataStatus.DELAYED),
    (QuoteMode.FROZEN, 99, 0, DataStatus.FROZEN),
    (QuoteMode.UNKNOWN, 99, 0, DataStatus.UNKNOWN),
])
def test_unusable_quote_modes_and_quote_sides(mode, bid, age, expected):
    quote = EquityQuote(
        QuoteSide(Decimal(bid), NOW - timedelta(seconds=age)), QuoteSide(Decimal(100), NOW),
        mode, "fixture quote",
    )
    assert all(
        reading.status is expected and reading.value is None
        for reading in quote_measurements(quote, NOW, timedelta(seconds=15))
    )


def test_missing_volume_is_not_zero_and_daily_history_needs_every_session():
    today = TradeBar(NOW - timedelta(minutes=1), Decimal(1), Decimal(0))
    prior = TradeBar(THURSDAY, Decimal(1), Decimal(0))
    history = TradeHistory((today, prior), NOW, "fixture trade bars")
    assert premarket_measurement(history, NOW - timedelta(minutes=1), NOW).value == 0
    assert premarket_measurement(history, NOW - timedelta(minutes=2), NOW).status is DataStatus.PARTIAL
    close, average = daily_measurements(history, (THURSDAY, date(2026, 7, 1)))
    assert close.value == 1
    assert average.status is DataStatus.PARTIAL


@pytest.mark.parametrize("criteria", [
    {"min_price": 20, "max_price": 10}, {"instrument_kind": "other"},
    {"min_gap_pct": "NaN"}, {"average_daily_sessions": True}, {"min_premarket_volume": -1},
])
def test_invalid_criteria_are_refused(criteria):
    with pytest.raises(ValidationError):
        profile("AAPL", **criteria)
