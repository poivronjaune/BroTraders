from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

from brotools.broker import Instrument, InstrumentKind, Order, OrderStatus, OrderType, Position, Side
from brotools.calendar.sessions import RegularSession
from brotools.risk.paper_orders import fresh_session_pnl, loss_cancellation_candidates

NOW = datetime(2026, 12, 18, 14, 30, 10, tzinfo=UTC)
STOCK = Instrument(symbol="TEST", currency="USD", kind=InstrumentKind.STOCK, broker_id="21")


def test_daily_pnl_must_arrive_after_todays_open_and_still_be_fresh():
    session = RegularSession(
        trading_date=date(2026, 12, 18), as_of=NOW,
        opens_at=datetime(2026, 12, 18, 14, 30, tzinfo=UTC),
    )
    assert fresh_session_pnl(NOW - timedelta(seconds=10), session)
    assert not fresh_session_pnl(NOW - timedelta(seconds=11), session)
    assert not fresh_session_pnl(NOW - timedelta(days=1), session)
    assert not fresh_session_pnl(NOW + timedelta(seconds=1), session)
    assert not fresh_session_pnl(None, session)


def test_even_excess_sell_orders_are_not_auto_cancelled_while_a_long_position_exists():
    position = Position(instrument=STOCK, quantity=D(3), average_cost=D(49))
    protective = Order(
        broker_order_id="1", durable_order_id="1", instrument=STOCK, side=Side.SELL,
        quantity=D(3), order_type=OrderType.STOP, status=OrderStatus.WORKING,
        stop_price=D(48), updated_at=NOW,
    )
    close = protective.model_copy(update={
        "broker_order_id": "2", "durable_order_id": "2", "order_type": OrderType.LIMIT,
    })
    candidates, alerts = loss_cancellation_candidates([position], [protective, close])
    assert not candidates
    assert alerts and "could affect protection" in alerts[0]
