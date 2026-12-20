"""IBKR translations for the scanner's read-only market data."""

import asyncio
from datetime import datetime
from decimal import Decimal

from ib_async import IB, Contract, Ticker

from .account import optional_decimal
from .interface import BrokerError
from .market_data import EquityQuote, QuoteMode, QuoteSide, TradeBar, TradeHistory
from .models import Instrument

QUOTE_MODES = {
    1: QuoteMode.LIVE, 2: QuoteMode.FROZEN, 3: QuoteMode.DELAYED, 4: QuoteMode.FROZEN,
}
QUOTE_TICK_SIDE = {1: 1, 2: 2, 66: 1, 67: 2}


def scan_contract(instrument: Instrument) -> Contract:
    broker_id = instrument.broker_id
    if not broker_id or not broker_id.isascii() or not broker_id.isdigit() or int(broker_id) <= 0:
        raise BrokerError("A qualified IBKR contract ID is required for scan data")
    return Contract(
        conId=int(broker_id), symbol=instrument.symbol, secType="STK", exchange="SMART",
        primaryExchange=instrument.exchange or "", currency=instrument.currency,
    )


def _positive(value: object) -> Decimal | None:
    number = optional_decimal(value)
    return number if number is not None and number > 0 else None


async def read_quote(ib: IB, contract: Contract, timeout: float) -> EquityQuote:
    """Wait briefly for both sides, then cancel this non-regulatory quote request."""
    updated = asyncio.Event()
    ticker = ib.reqMktData(contract)
    sides: dict[int, QuoteSide] = {}
    mode = QuoteMode.UNKNOWN

    def on_update(current: Ticker) -> None:
        nonlocal mode
        declared = QUOTE_MODES.get(current.marketDataType, QuoteMode.UNKNOWN)
        if declared is not QuoteMode.UNKNOWN and declared is not mode:
            if mode is not QuoteMode.UNKNOWN:
                sides.clear()
            mode = declared
        if any(tick.tickType in (66, 67) for tick in current.ticks) and mode in (
            QuoteMode.LIVE, QuoteMode.UNKNOWN,
        ):
            sides.clear()
            mode = QuoteMode.DELAYED
        for tick in current.ticks:
            side = QUOTE_TICK_SIDE.get(tick.tickType)
            if side is None or (mode is QuoteMode.DELAYED and tick.tickType in (1, 2)):
                continue
            price = _positive(tick.price)
            if price is not None and tick.time.utcoffset() is not None:
                sides[side] = QuoteSide(price, tick.time)
        if _positive(current.bid) is None:
            sides.pop(1, None)
        if _positive(current.ask) is None:
            sides.pop(2, None)
        if len(sides) == 2 and mode is not QuoteMode.UNKNOWN:
            updated.set()

    ticker.updateEvent += on_update
    try:
        try:
            async with asyncio.timeout(timeout):
                await updated.wait()
        except TimeoutError:
            pass  # Return the observed sides and let the scan explain what's missing.
        return EquityQuote(sides.get(1), sides.get(2), mode, "IBKR bid/ask (receipt time)")
    finally:
        ticker.updateEvent -= on_update
        ib.cancelMktData(contract)


async def read_trade_history(
    ib: IB, contract: Contract, end_at: datetime, days: int, *, daily: bool, timeout: float,
) -> tuple[TradeBar, ...]:
    rows = await ib.reqHistoricalDataAsync(
        contract, endDateTime=end_at, durationStr=f"{days} D",
        barSizeSetting="1 day" if daily else "1 min", whatToShow="TRADES",
        useRTH=daily, formatDate=2, timeout=timeout,
    )
    bars = []
    for row in rows:
        volume = optional_decimal(row.volume)
        if volume is not None and volume < 0:
            volume = None
        bars.append(TradeBar(row.date, _positive(row.close), volume))
    return tuple(bars)
