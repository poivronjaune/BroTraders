"""IBKR account data, converted to the platform's own types (M1-T2).

The conversion functions here are pure: they take ``ib_async`` objects and
return the frozen models of :mod:`brotools.broker.models`. The command at the
bottom prints a snapshot from a paper account and any live events that arrive.

    python -m brotools.broker.account
    python -m brotools.broker.account --watch

No order is placed or changed.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from ib_async import (
    AccountValue,
    CommissionReport,
    Contract,
    Fill,
    Order as IbOrder,
    PnL,
    PnLSingle,
    PortfolioItem,
    Position as IbPosition,
    Trade,
)

from ..calendar import Clock, RealClock
from ..common.logs import LOG_FOLDER, close_logging
from ..common.settings import DEFAULT_PATH, Settings, SettingsError
from ..common.startup import start
from .interface import BrokerError

if TYPE_CHECKING:  # imported at run time to avoid a cycle with the adapter
    from .ibkr import IbkrBroker
from .models import (
    AccountSummary,
    Commission,
    CurrencyBalance,
    Execution,
    Instrument,
    InstrumentKind,
    Order,
    OrderStatus,
    OrderType,
    Position,
    Side,
    TimeInForce,
)

log = logging.getLogger(__name__)

# IBKR's sentinel for a number that was not sent.
UNSET_DOUBLE = 1.7976931348623157e308
_UNSET_DECIMAL = Decimal(str(UNSET_DOUBLE))

ORDER_TYPES = {
    "MKT": OrderType.MARKET,
    "LMT": OrderType.LIMIT,
    "STP": OrderType.STOP,
    "STP LMT": OrderType.STOP_LIMIT,
    "TRAIL": OrderType.TRAILING_STOP,
    "TRAIL LIMIT": OrderType.TRAILING_STOP,
}

ORDER_STATUSES = {
    "PendingSubmit": OrderStatus.PENDING,
    "ApiPending": OrderStatus.PENDING,
    "PreSubmitted": OrderStatus.WORKING,
    "Submitted": OrderStatus.WORKING,
    "PendingCancel": OrderStatus.PENDING_CANCEL,
    "Filled": OrderStatus.FILLED,
    "Cancelled": OrderStatus.CANCELLED,
    "ApiCancelled": OrderStatus.CANCELLED,
    "Inactive": OrderStatus.INACTIVE,
    "Rejected": OrderStatus.REJECTED,
    "ValidationError": OrderStatus.PENDING,
    "ApiUpdate": OrderStatus.WORKING,
}

TIME_IN_FORCE = {
    "DAY": TimeInForce.DAY,
    "GTC": TimeInForce.GTC,
    "GTD": TimeInForce.GTD,
}

SIDES = {
    "B": Side.BUY,
    "BUY": Side.BUY,
    "BOT": Side.BUY,
    "SLONG": Side.BUY,
    "S": Side.SELL,
    "SELL": Side.SELL,
    "SLD": Side.SELL,
    "SSHORT": Side.SELL,
}


def decimal(value: object) -> Decimal:
    """Convert an IBKR number to ``Decimal`` without binary rounding."""
    number = optional_decimal(value)
    return number if number is not None else Decimal(0)


def optional_decimal(value: object) -> Decimal | None:
    """A number that may be absent, for example a price before a fill."""
    if value is None or value == "":
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (ArithmeticError, ValueError):
        return None
    return None if not number.is_finite() or number.copy_abs() == _UNSET_DECIMAL else number


def price(value: object) -> Decimal | None:
    """A price that is present and greater than zero."""
    number = optional_decimal(value)
    return number if number is not None and number > 0 else None


def aware(value: object, clock: Clock | None = None) -> datetime:
    """A broker time as an aware datetime. Unknown times are marked as now."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            parsed = None
        if parsed is not None:
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return (clock or RealClock()).now()


def currency(value: str | None, base: str = "USD") -> str:
    """IBKR's ``BASE`` and ``All`` mean the account's base currency."""
    if not value or value in ("BASE", "All"):
        return base
    return value.upper()


def instrument(contract: Contract) -> Instrument:
    """The platform's instrument, without any ``ib_async`` type."""
    code = (contract.currency or "").upper()
    if not (len(code) == 3 and code.isascii() and code.isalpha()) or code == "ALL":
        raise ValueError("IBKR instrument has no explicit currency")
    sec_type = (contract.secType or "STK").upper()
    kind = InstrumentKind.STOCK if sec_type in ("STK", "ETF") else InstrumentKind.OTHER
    if sec_type == "ETF":
        kind = InstrumentKind.ETF
    return Instrument(
        symbol=contract.symbol or contract.localSymbol,
        currency=code,
        kind=kind,
        exchange=contract.primaryExchange or contract.exchange or None,
        broker_id=str(contract.conId) if contract.conId else None,
    )


def account_summary(
    values: list[AccountValue],
    account_id: str,
    pnl: PnL | None = None,
    clock: Clock | None = None,
) -> AccountSummary:
    """Build the account view from account summary and account update values.

    ``values`` may hold both: the snapshot from ``accountSummaryAsync`` and the
    streaming ``accountValues``. The latter carries the per-currency cash and
    exchange rates. ``pnl`` is IBKR's live PnL subscription, the only source of
    today's profit and loss; the other totals are since a position was opened.
    """
    rows = [value for value in values if value.account in (account_id, "All", "")]

    # The currency of NetLiquidation is the account's base currency. Summary
    # values and streaming values can both say "BASE", so look for a real code.
    base = "USD"
    for tag in ("NetLiquidation", "TotalCashValue", "BuyingPower"):
        found = next(
            (currency(row.currency) for row in rows
             if row.tag == tag and len(row.currency or "") == 3),
            None,
        )
        if found:
            base = found
            break

    raw: dict[tuple[str, str], Decimal] = {}
    cash: dict[str, Decimal] = {}
    for row in rows:
        code = currency(row.currency, base)
        if row.tag in (
            "NetLiquidation", "TotalCashValue", "BuyingPower",
            "CashBalance", "TotalCashBalance", "ExchangeRate",
        ):
            raw[(row.tag, code)] = decimal(row.value)
        if row.tag in ("CashBalance", "TotalCashBalance"):
            # An explicit currency is better than IBKR's "BASE" duplicate.
            if code not in cash or row.currency not in ("BASE", "All", ""):
                cash[code] = decimal(row.value)

    def total(tag: str) -> Decimal:
        return raw.get((tag, base), Decimal(0))

    balances = []
    for code in sorted(cash):
        rate = decimal(1) if code == base else raw.get(("ExchangeRate", code), Decimal(0))
        if rate <= 0:
            continue  # no rate from IBKR: never invent one
        balances.append(
            CurrencyBalance(currency=code, cash=cash[code], rate_to_base=rate)
        )

    daily = optional_decimal(getattr(pnl, "dailyPnL", None))
    return AccountSummary(
        account_id=account_id,
        base_currency=base,
        net_liquidation=total("NetLiquidation"),
        total_cash=total("TotalCashValue"),
        buying_power=total("BuyingPower"),
        daily_pnl=daily,
        balances=tuple(balances),
        as_of=(clock or RealClock()).now(),
    )


def position(
    row: IbPosition,
    portfolio: PortfolioItem | None = None,
    pnl: PnLSingle | None = None,
    clock: Clock | None = None,
) -> Position:
    """Convert an IBKR position and its optional live price and PnL."""
    quantity = decimal(row.position)
    result = Position(
        instrument=instrument(row.contract),
        quantity=quantity,
        average_cost=decimal(
            row.avgCost if row.avgCost is not None
            else getattr(portfolio, "averageCost", None)
        ),
    )

    market_price = price(getattr(portfolio, "marketPrice", None))
    market_value = optional_decimal(getattr(portfolio, "marketValue", None))
    unrealized = optional_decimal(getattr(portfolio, "unrealizedPNL", None))
    realized = optional_decimal(getattr(portfolio, "realizedPNL", None))

    if pnl is not None:
        if market_value is None:
            market_value = optional_decimal(pnl.value)
        if market_price is None and market_value is not None and quantity:
            market_price = price(abs(market_value) / abs(quantity))
        if unrealized is None:
            unrealized = optional_decimal(pnl.unrealizedPnL)
        if realized is None:
            realized = optional_decimal(pnl.realizedPnL)

    return result.model_copy(
        update={
            "market_price": market_price,
            "market_value": market_value,
            "unrealized_pnl": unrealized,
            "realized_pnl": realized,
        }
    )


def order_id(order: IbOrder) -> str:
    """The stable id of an order, including one entered by hand."""
    return str(order.permId or order.orderId)


def order(trade: Trade, clock: Clock | None = None) -> Order:
    """Convert an IBKR trade, including orders placed outside the platform."""
    source = trade.order
    status = trade.orderStatus
    raw_type = (source.orderType or "").upper()
    raw_status = status.status or ""
    side = SIDES.get((source.action or "").upper())
    if side is None:
        raise ValueError(f"unsupported IBKR order action {source.action!r}")

    is_trail = raw_type in ("TRAIL", "TRAIL LIMIT")
    trail_percent = price(source.trailingPercent) if is_trail else None
    trail_amount = None
    if is_trail and trail_percent is None:
        trail_amount = price(source.auxPrice)
    stop_price = price(source.trailStopPrice) if is_trail else None
    if stop_price is None and raw_type in ("STP", "STP LMT"):
        stop_price = price(source.auxPrice)

    last = trade.log[-1] if trade.log else None
    filled = optional_decimal(status.filled)
    if filled is None:
        filled = optional_decimal(source.filledQuantity)
    order_status = ORDER_STATUSES.get(raw_status, OrderStatus.INACTIVE)
    if last is not None and last.errorCode == 201:
        order_status = OrderStatus.REJECTED
    message = (
        status.whyHeld
        or source.advancedErrorOverride
        or trade.advancedError
        or (last.message if last is not None else None)
        or None
    )
    return Order(
        broker_order_id=order_id(source),
        instrument=instrument(trade.contract),
        side=side,
        quantity=decimal(source.totalQuantity),
        order_type=ORDER_TYPES.get(raw_type, OrderType.OTHER),
        status=order_status,
        time_in_force=TIME_IN_FORCE.get((source.tif or "").upper(), TimeInForce.OTHER),
        reference=source.orderRef or None,
        parent_id=str(source.parentPermId or source.parentId)
        if source.parentPermId or source.parentId else None,
        oca_group=source.ocaGroup or None,
        limit_price=price(source.lmtPrice),
        stop_price=stop_price,
        trail_amount=trail_amount,
        trail_percent=trail_percent,
        filled_quantity=filled if filled is not None else Decimal(0),
        filled_quantity_known=filled is not None,
        average_fill_price=price(status.avgFillPrice),
        message=message,
        updated_at=aware(last.time if last is not None else None, clock),
        durable_order_id=str(source.permId) if source.permId else None,
    )


def commission(fill: Fill, report: CommissionReport | None = None) -> Commission:
    """IBKR's cost is positive and a rebate is negative; keep that sign."""
    source = report or fill.commissionReport
    amount = optional_decimal(
        getattr(source, "commissionAndFees", None)
        if source is not None else None
    )
    if amount is None:
        amount = Decimal(0)
    return Commission(
        execution_id=(source.execId if source is not None and source.execId
                      else fill.execution.execId),
        amount=amount,
        currency=currency(
            getattr(source, "currency", None), fill.contract.currency
        ),
        realized_pnl=optional_decimal(getattr(source, "realizedPNL", None)),
    )


def execution(
    fill: Fill,
    reference: str | None = None,
    clock: Clock | None = None,
) -> Execution:
    """Convert a fill, with its commission if IBKR has already sent it."""
    source = fill.execution
    side = SIDES.get((source.side or "").upper())
    if side is None:
        raise ValueError(f"unsupported IBKR execution side {source.side!r}")
    broker_order_id = str(source.permId or source.orderId)
    report = fill.commissionReport
    has_commission = report is not None and bool(
        report.execId
        or report.commissionAndFees is not None
        or report.realizedPNL is not None
    )
    base, _, revision = source.execId.rpartition(".")
    correction_group = None
    if (
        base and revision.isascii() and revision.isdigit()
        and source.permId and source.cumQty is not None
    ):
        correction_group = (
            f"{base}:{source.acctNumber}:{source.permId}:{fill.contract.conId}:"
            f"{side.value}:{decimal(source.shares).normalize()}:{decimal(source.cumQty).normalize()}"
        )
    return Execution(
        execution_id=source.execId,
        broker_order_id=broker_order_id,
        instrument=instrument(fill.contract),
        side=side,
        quantity=decimal(source.shares),
        price=decimal(source.price),
        time=aware(source.time, clock),
        reference=reference if reference is not None else source.orderRef or None,
        commission=commission(fill, report) if has_commission else None,
        correction_group=correction_group,
        revision=int(revision) if correction_group else 0,
        durable_order_id=str(source.permId) if source.permId else None,
    )


def describe(events: list[object]) -> None:
    """Print live events in a readable way, for the command below."""
    for event in events:
        if isinstance(event, AccountSummary):
            print(
                f"Account {event.account_id}: net {event.net_liquidation} "
                f"{event.base_currency}, daily PnL {event.daily_pnl}"
            )
        elif isinstance(event, Position):
            print(
                f"Position {event.instrument.symbol}: {event.quantity} @ "
                f"{event.average_cost}, market {event.market_price}"
            )
        elif isinstance(event, Order):
            print(
                f"Order {event.broker_order_id}: {event.side.value} "
                f"{event.quantity} {event.instrument.symbol} {event.status.value}"
            )
        elif isinstance(event, Execution):
            print(
                f"Fill {event.execution_id}: {event.side.value} "
                f"{event.quantity} @ {event.price}"
            )
        elif isinstance(event, Commission):
            print(
                f"Commission {event.execution_id}: {event.amount} "
                f"{event.currency}, realized {event.realized_pnl}"
            )


async def print_data(broker: IbkrBroker, watch: bool = False) -> int:
    """Print a snapshot, then live events for a while (or until Ctrl+C)."""
    print(f"Connecting to {broker.address} ...")
    try:
        status = await broker.connect()
    except BrokerError as error:
        print(f"Failed. {error}")
        return 1
    print(f"Connected to {status.account_type.value} account {status.account_id}")

    events: list[object] = []
    unsubscribe = broker.subscribe(events.append)
    try:
        summary = await broker.account_summary()
        print(f"\nAccount: {summary.account_id}, base currency {summary.base_currency}")
        print(f"  Net liquidation: {summary.net_liquidation}")
        print(f"  Cash:            {summary.total_cash}")
        print(f"  Buying power:    {summary.buying_power}")
        print(f"  Daily PnL:       {summary.daily_pnl}")
        for balance in summary.balances:
            print(
                f"  Balance:         {balance.cash} {balance.currency} "
                f"(1 {balance.currency} = {balance.rate_to_base} "
                f"{summary.base_currency})"
            )

        print("\nPositions:")
        positions = await broker.positions()
        for row in positions:
            print(
                f"  {row.instrument.symbol}: {row.quantity} @ {row.average_cost}; "
                f"market {row.market_price}; unrealized {row.unrealized_pnl}"
            )
        if not positions:
            print("  (none)")

        print("\nOpen orders:")
        orders = await broker.open_orders()
        for row in orders:
            print(
                f"  {row.broker_order_id}: {row.side.value} {row.quantity} "
                f"{row.instrument.symbol}, {row.status.value}, "
                f"filled {row.filled_quantity}"
            )
        if not orders:
            print("  (none)")

        print("\nFills:")
        fills = await broker.executions()
        for row in fills:
            print(
                f"  {row.execution_id}: {row.side.value} {row.quantity} "
                f"@ {row.price}; commission "
                f"{row.commission.amount if row.commission else 'not received'}"
            )
        if not fills:
            print("  (none)")

        print("\nListening for live updates ...")
        events.clear()
        if watch:
            print("Press Ctrl+C to stop.")
            await asyncio.Event().wait()
        else:
            await asyncio.sleep(2)
        describe(events)
        if not events:
            print("  (none in this window)")
        latest = [event for event in events if isinstance(event, AccountSummary)]
        if latest:
            last = latest[-1]
            print(
                f"\nLatest account update: net {last.net_liquidation} "
                f"{last.base_currency}, daily PnL {last.daily_pnl}"
            )
    finally:
        unsubscribe()
        await broker.disconnect()
        print("\nDisconnected")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m brotools.broker.account",
        description="Print paper account data from TWS or IB Gateway.",
    )
    parser.add_argument(
        "--watch", action="store_true", help="keep showing live events until Ctrl+C"
    )
    parser.add_argument(
        "--verbose", action="store_true", help="also show ib_async's messages"
    )
    parser.add_argument("--file", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--logs", type=Path, default=LOG_FOLDER)
    args = parser.parse_args(argv)

    library = logging.getLogger("ib_async")
    if args.verbose:
        logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    else:
        library.addHandler(logging.NullHandler())
        library.propagate = False

    try:
        from .ibkr import IbkrBroker  # ib_async belongs to the running loop

        settings: Settings = start(args.file, args.logs)

        async def run() -> int:
            broker = IbkrBroker(settings.connection)
            return await print_data(broker, args.watch)

        return asyncio.run(run())
    except SettingsError:
        return 1  # already logged
    except KeyboardInterrupt:
        print("\nStopped")
        return 0
    finally:
        close_logging()


if __name__ == "__main__":
    sys.exit(main())
