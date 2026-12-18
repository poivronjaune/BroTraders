"""IBKR wire mapping for the fixed M2 paper bracket."""

from collections.abc import Callable

from ib_async import Contract, Order as IbOrder

from .interface import OrderNotSentError
from .models import BracketRequest, Order, OrderStatus, OrderType, Side, TimeInForce


def fixed_bracket(
    request: BracketRequest, account_id: str, next_id: Callable[[], int],
) -> tuple[Contract, tuple[IbOrder, ...]]:
    entry, stop, target = request.entry, request.stop_loss, request.take_profit
    instrument = entry.instrument
    if (
        entry.side is not Side.BUY or entry.order_type is not OrderType.LIMIT
        or entry.time_in_force is not TimeInForce.DAY
        or stop.order_type is not OrderType.STOP or target is None
        or stop.time_in_force is not TimeInForce.GTC or target.time_in_force is not TimeInForce.GTC
        or any(leg.outside_regular_hours for leg in (entry, stop, target))
        or not instrument.exchange or instrument.currency != "USD"
        or not (instrument.broker_id or "").isascii() or not instrument.broker_id.isdecimal()
    ):
        raise OrderNotSentError("Only a qualified long US paper limit bracket is supported")

    contract = Contract(
        conId=int(instrument.broker_id), symbol=instrument.symbol, secType="STK",
        exchange="SMART", primaryExchange=instrument.exchange, currency=instrument.currency,
    )
    orders = []
    parent = next_id()
    # Only the last attached order transmits. TWS then releases the entire bracket.
    for leg, order_type in ((entry, "LMT"), (target, "LMT"), (stop, "STP")):
        is_parent = leg is entry
        order = IbOrder(
            orderId=parent if is_parent else next_id(), account=account_id,
            action=leg.side.value.upper(), totalQuantity=leg.quantity, orderType=order_type,
            orderRef=leg.reference, tif=leg.time_in_force.value.upper(), outsideRth=False,
            parentId=0 if is_parent else parent, transmit=leg is stop,
        )
        if leg.limit_price is not None:
            order.lmtPrice = float(leg.limit_price)
        if leg.stop_price is not None:
            order.auxPrice = float(leg.stop_price)
        orders.append(order)
    return contract, tuple(orders)


def unchanged_unfilled_entry(original: Order, current: Order) -> bool:
    """A fresh local echo must still describe the targeted unfilled order."""
    return (
        original.durable_order_id == current.durable_order_id
        and original.reference == current.reference
        and original.instrument.broker_id == current.instrument.broker_id
        and original.side is current.side and original.quantity == current.quantity
        and original.order_type is current.order_type and original.limit_price == current.limit_price
        and original.stop_price == current.stop_price
        and not current.parent_id and not current.oca_group
        and current.filled_quantity_known and not current.filled_quantity
        and current.status in (OrderStatus.WORKING, OrderStatus.PENDING)
    )
