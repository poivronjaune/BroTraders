from datetime import UTC, datetime
from decimal import Decimal as D

from brotools.broker import Instrument, InstrumentKind, Order, OrderStatus, OrderType, Position, Side
from brotools.trading.reconciliation import protection_alerts


def test_stop_coverage_uses_remaining_shares_and_counts_alternative_stops_once():
    stock = Instrument(symbol="TEST", currency="USD", kind=InstrumentKind.STOCK, broker_id="1")
    position = Position(instrument=stock, quantity=D(3), average_cost=D(50), market_price=D(50))
    stop = Order(
        broker_order_id="stop", instrument=stock, quantity=D(4), filled_quantity=D(2),
        side=Side.SELL, order_type=OrderType.STOP, status=OrderStatus.WORKING,
        stop_price=D(49), oca_group="protect", updated_at=datetime(2026, 12, 18, tzinfo=UTC),
    )
    other = stop.model_copy(update={"broker_order_id": "other"})
    assert protection_alerts([position], [stop, other]) == ("TEST: working stops cover 2 of 3 shares",)
    assert protection_alerts([position], [stop.model_copy(update={"quantity": D(5)})]) == ()
    assert protection_alerts([position], [stop.model_copy(update={"status": OrderStatus.INACTIVE})]) == (
        "TEST: working stops cover 0 of 3 shares",
    )
