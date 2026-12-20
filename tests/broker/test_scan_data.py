import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from ib_async import Contract, Ticker, TickData

from brotools.broker.market_data import QuoteMode, TradeBar
from brotools.broker.scan_data import read_quote, read_trade_history

NOW = datetime(2026, 7, 6, 13, 30, tzinfo=UTC)


class Quotes:
    def __init__(self, market_data_type, ticks):
        self.ticker = Ticker()
        self.market_data_type = market_data_type
        self.ticks = ticks
        self.cancelled = []

    def reqMktData(self, contract):
        if self.ticks:
            asyncio.get_running_loop().call_soon(self.publish)
        return self.ticker

    def publish(self):
        self.ticker.marketDataType = self.market_data_type
        self.ticker.bid, self.ticker.ask = 99, 101
        self.ticker.ticks = [TickData(NOW, kind, price, 1) for kind, price in self.ticks]
        self.ticker.updateEvent.emit(self.ticker)

    def cancelMktData(self, contract):
        self.cancelled.append(contract)


@pytest.mark.parametrize(("kind", "ticks", "expected"), [
    (1, ((1, 99), (2, 101)), QuoteMode.LIVE),
    (3, ((66, 99), (67, 101)), QuoteMode.DELAYED),
    (None, ((66, 99), (67, 101)), QuoteMode.DELAYED),
    (2, ((1, 99), (2, 101)), QuoteMode.FROZEN),
])
def test_quote_reads_tick_time_and_cancels_subscription(kind, ticks, expected):
    ib = Quotes(kind, ticks)
    contract = Contract(conId=1, exchange="SMART")
    result = asyncio.run(read_quote(ib, contract, 1))
    assert result.mode is expected
    assert result.bid.price == Decimal(99) and result.ask.received_at == NOW
    assert ib.cancelled == [contract]
    assert len(ib.ticker.updateEvent) == 0


def test_quote_timeout_releases_subscription():
    ib = Quotes(None, ())
    contract = Contract(conId=1, exchange="SMART")
    quote = asyncio.run(read_quote(ib, contract, 0))
    assert quote.mode is QuoteMode.UNKNOWN and quote.bid is None
    assert ib.cancelled == [contract]


def test_trade_history_requests_utc_minutes_or_regular_session_days():
    contract = Contract(conId=1, exchange="SMART")
    timestamp = date(2026, 7, 2)
    request = AsyncMock(return_value=[SimpleNamespace(date=timestamp, close=100.1, volume=-1)])
    ib = SimpleNamespace(reqHistoricalDataAsync=request)
    bars = asyncio.run(read_trade_history(ib, contract, NOW, 20, daily=True, timeout=10))
    assert bars == (TradeBar(timestamp, Decimal("100.1"), None),)
    request.assert_awaited_once_with(
        contract, endDateTime=NOW, durationStr="20 D", barSizeSetting="1 day",
        whatToShow="TRADES", useRTH=True, formatDate=2, timeout=10,
    )
    request.reset_mock()
    request.return_value = [SimpleNamespace(date=NOW, close=100, volume=0)]
    bars = asyncio.run(read_trade_history(ib, contract, NOW, 1, daily=False, timeout=10))
    assert bars == (TradeBar(NOW, Decimal(100), Decimal(0)),)
    request.assert_awaited_once_with(
        contract, endDateTime=NOW, durationStr="1 D", barSizeSetting="1 min",
        whatToShow="TRADES", useRTH=False, formatDate=2, timeout=10,
    )
