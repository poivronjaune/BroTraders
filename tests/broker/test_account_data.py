"""M1-T2: IBKR values become the platform's own account types (PRD 6).

The objects come from ``ib_async`` itself. Only the values are made up; there is
no fake broker, and no connection to TWS is needed for these tests.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from ib_async import (
    AccountValue,
    CommissionReport,
    Contract,
    Execution,
    Fill,
    Order as IbOrder,
    OrderStatus as IbOrderStatus,
    PnL,
    PnLSingle,
    PortfolioItem,
    Position as IbPosition,
    Trade,
    TradeLogEntry,
)

from brotools.broker import account as convert
from brotools.broker.interface import NotConnectedError
from brotools.broker.ibkr import IbkrBroker
from brotools.broker.models import (
    AccountSummary,
    AccountType,
    Commission,
    ConnectionState,
    Execution as PlatformExecution,
    InstrumentKind,
    OrderStatus,
    OrderType,
    Position,
    Side,
    TimeInForce,
)
from brotools.calendar import Clock
from brotools.common.settings import ConnectionSettings

NOW = datetime(2026, 12, 16, 19, 0, tzinfo=UTC)


class FixedClock(Clock):
    def now(self):
        return NOW

    async def sleep_until(self, moment):
        raise NotImplementedError


def contract(symbol="AAPL", con_id=265598, currency="USD"):
    return Contract(
        secType="STK", conId=con_id, symbol=symbol,
        exchange="SMART", primaryExchange="NASDAQ", currency=currency,
    )


def values(rows):
    return [AccountValue("DU6285381", tag, str(value), code, "") for tag, value, code in rows]


def test_decimal_conversion_uses_strings_and_handles_unset():
    assert convert.decimal(1.1) == Decimal("1.1")
    assert convert.decimal(Decimal("2.25")) == Decimal("2.25")
    assert convert.decimal(convert.UNSET_DOUBLE) == Decimal(0)
    assert convert.optional_decimal(None) is None
    assert convert.optional_decimal(str(convert.UNSET_DOUBLE)) is None
    assert convert.optional_decimal(float("nan")) is None
    assert convert.optional_decimal(0.0) == Decimal("0")
    assert convert.price(Decimal("-1")) is None
    assert convert.price(Decimal("0")) is None


def test_account_summary_uses_base_currency_and_ibkr_rates():
    summary = values([
        ("NetLiquidation", "5520.36", "CAD"),
        ("TotalCashValue", "5521.87", "CAD"),
        ("BuyingPower", "18293.63", "CAD"),
    ])
    stream = values([
        ("NetLiquidation", "5520.36", "CAD"),
        ("CashBalance", "5521.8698", "BASE"),
        ("CashBalance", "6811.19", "CAD"),
        ("CashBalance", "-890.4758", "USD"),
        ("ExchangeRate", "1.00", "BASE"),
        ("ExchangeRate", "1.00", "CAD"),
        ("ExchangeRate", "1.44774", "USD"),
    ])
    result = convert.account_summary(
        summary + stream, "DU6285381", PnL(dailyPnL=12.5), clock=FixedClock()
    )

    assert isinstance(result, AccountSummary)
    assert result.base_currency == "CAD"
    assert result.net_liquidation == Decimal("5520.36")
    assert result.buying_power == Decimal("18293.63")
    assert result.daily_pnl == Decimal("12.5")
    assert result.as_of == NOW
    assert [(b.currency, b.cash, b.rate_to_base) for b in result.balances] == [
        ("CAD", Decimal("6811.19"), Decimal("1")),
        ("USD", Decimal("-890.4758"), Decimal("1.44774")),
    ]


def test_daily_pnl_is_unknown_when_no_pnl_subscription():
    result = convert.account_summary([], "DU6285381", clock=FixedClock())
    assert result.daily_pnl is None
    assert result.net_liquidation == Decimal(0)


def test_position_joins_ibkr_position_portfolio_and_single_pnl():
    row = IbPosition("DU6285381", contract(), Decimal("10"), Decimal("20"))
    item = PortfolioItem(
        contract(), Decimal("10"), Decimal("21.55"), Decimal("215.5"),
        Decimal("20"), Decimal("15.5"), Decimal("1"), "DU6285381",
    )
    pnl = PnLSingle(
        account="DU6285381", conId=265598, dailyPnL=1.0,
        unrealizedPnL=15.5, realizedPnL=1.0, position=Decimal("10"),
        value=215.5,
    )

    result = convert.position(row, item, pnl, clock=FixedClock())

    assert isinstance(result, Position)
    assert result.instrument.kind is InstrumentKind.STOCK
    assert result.instrument.broker_id == "265598"
    assert result.quantity == Decimal("10")
    assert result.market_price == Decimal("21.55")
    assert result.market_value == Decimal("215.5")
    assert result.unrealized_pnl == Decimal("15.5")
    assert result.realized_pnl == Decimal("1")


def test_position_uses_single_pnl_when_portfolio_has_no_price():
    row = IbPosition("DU6285381", contract(), Decimal("-3"), Decimal("50"))
    pnl = PnLSingle(
        account="DU6285381", conId=265598, unrealizedPnL=-4.5, value=-148.5
    )
    result = convert.position(row, None, pnl, clock=FixedClock())
    assert result.quantity == Decimal("-3")
    assert result.market_value == Decimal("-148.5")
    assert result.market_price == Decimal("49.5")
    assert result.unrealized_pnl == Decimal("-4.5")


def test_manual_stop_order_is_converted_without_a_platform_reference():
    source = IbOrder(
        orderId=12, permId=345, action="SELL", totalQuantity=Decimal("5"),
        orderType="STP LMT", lmtPrice=Decimal("18.5"), auxPrice=Decimal("19"),
        tif="DAY", orderRef="", parentId=7,
    )
    status = IbOrderStatus(
        orderId=12, status="PreSubmitted", filled=Decimal("0"),
        remaining=Decimal("5"), whyHeld="",
    )
    trade = Trade(contract(), source, status)
    trade.log.append(TradeLogEntry(NOW, "PreSubmitted"))

    result = convert.order(trade, clock=FixedClock())

    assert result.broker_order_id == "345"
    assert result.side is Side.SELL
    assert result.quantity == Decimal("5")
    assert result.order_type is OrderType.STOP_LIMIT
    assert result.status is OrderStatus.WORKING
    assert result.time_in_force is TimeInForce.DAY
    assert result.parent_id == "7"
    assert result.reference is None
    assert result.limit_price == Decimal("18.5")
    assert result.stop_price == Decimal("19")
    assert result.trail_amount is None
    assert result.updated_at == NOW


def test_trailing_order_keeps_trail_details():
    source = IbOrder(
        orderId=13, action="BUY", totalQuantity=Decimal("2"),
        orderType="TRAIL", auxPrice=Decimal("0.5"),
        trailStopPrice=Decimal("51.5"), tif="GTC",
    )
    trade = Trade(contract(), source, IbOrderStatus(status="Submitted"))
    result = convert.order(trade, clock=FixedClock())
    assert result.order_type is OrderType.TRAILING_STOP
    assert result.stop_price == Decimal("51.5")
    assert result.trail_amount == Decimal("0.5")
    assert result.trail_percent is None


def test_comission_keeps_ibkr_sign_and_realized_result():
    execution = Execution(
        execId="0001", time=NOW, acctNumber="DU6285381", side="BOT",
        shares=Decimal("10"), price=Decimal("20"), orderId=12,
    )
    fill = Fill(contract(), execution, CommissionReport(), NOW)
    report = CommissionReport(
        execId="0001", commissionAndFees=Decimal("1.05"), currency="USD",
        realizedPNL=Decimal("-0.25"),
    )

    result = convert.commission(fill, report)

    assert isinstance(result, Commission)
    assert result.execution_id == "0001"
    assert result.amount == Decimal("1.05")
    assert result.currency == "USD"
    assert result.realized_pnl == Decimal("-0.25")


def test_execution_uses_execution_reference_and_optional_commission():
    execution = Execution(
        execId="0002", time=NOW, acctNumber="DU6285381", side="SLD",
        shares=Decimal("4"), price=Decimal("22.25"), permId=345,
        orderRef="strategy-1",
    )
    fill = Fill(contract(), execution, CommissionReport(), NOW)

    result = convert.execution(fill, clock=FixedClock())

    assert isinstance(result, PlatformExecution)
    assert result.execution_id == "0002"
    assert result.broker_order_id == "345"
    assert result.side is Side.SELL
    assert result.quantity == Decimal("4")
    assert result.price == Decimal("22.25")
    assert result.time == NOW
    assert result.reference == "strategy-1"
    assert result.commission is None


def test_queries_need_a_connection():
    async def run():
        broker = IbkrBroker(ConnectionSettings())
        for call in (
            broker.account_summary(), broker.positions(),
            broker.open_orders(), broker.executions(),
        ):
            with pytest.raises(NotConnectedError):
                await call

    import asyncio

    asyncio.run(run())


def test_fill_uses_trade_time_and_identifies_broker_corrections():
    def convert_fill(revision, cumulative):
        source = Execution(
            execId=f"0002.0003.01.{revision}", time=NOW, acctNumber="DU6285381",
            side="SLD", shares=Decimal(4), price=Decimal(22), permId=345,
            cumQty=Decimal(cumulative),
        )
        return convert.execution(Fill(
            contract(), source, CommissionReport(), NOW + timedelta(minutes=1)
        ))

    first = convert_fill("01", 4)
    correction = convert_fill("02", 4)
    other = convert_fill("01", 8)
    assert first.time == NOW
    assert first.correction_group == correction.correction_group != other.correction_group
    assert correction.revision == 2
