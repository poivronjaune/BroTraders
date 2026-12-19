"""IBKR wire mapping for a fixed bracket or attached trailing stop."""

from collections.abc import Callable

from ib_async import Contract, Order as IbOrder

from .interface import OrderNotSentError
from .models import BracketRequest, Order, OrderStatus, OrderType, Side, TimeInForce


def paper_bracket(
    request: BracketRequest, account_id: str, next_id: Callable[[], int],
) -> tuple[Contract, tuple[IbOrder, ...]]:
    entry, stop, target = request.entry, request.stop_loss, request.take_profit
    instrument = entry.instrument
    trailing = stop.order_type is OrderType.TRAILING_STOP
    supported_exit = (
        trailing and target is None and stop.stop_price is not None
        or stop.order_type is OrderType.STOP and target is not None
    )
    legs = (entry, target, stop) if target is not None else (entry, stop)
    if (
        entry.side is not Side.BUY or entry.order_type is not OrderType.LIMIT
        or entry.time_in_force is not TimeInForce.DAY
        or not supported_exit
        or any(leg.time_in_force is not TimeInForce.GTC for leg in legs[1:])
        or any(leg.outside_regular_hours for leg in legs)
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
    types = {OrderType.LIMIT: "LMT", OrderType.STOP: "STP", OrderType.TRAILING_STOP: "TRAIL"}
    for leg in legs:
        is_parent = leg is entry
        order = IbOrder(
            orderId=parent if is_parent else next_id(), account=account_id,
            action=leg.side.value.upper(), totalQuantity=leg.quantity, orderType=types[leg.order_type],
            orderRef=leg.reference, tif=leg.time_in_force.value.upper(), outsideRth=False,
            parentId=0 if is_parent else parent, transmit=leg is stop,
        )
        if leg.limit_price is not None:
            order.lmtPrice = float(leg.limit_price)
        if leg.order_type is OrderType.TRAILING_STOP:
            order.trailStopPrice = leg.stop_price
            if leg.trail_amount is not None:
                order.auxPrice = leg.trail_amount
            else:
                order.trailingPercent = leg.trail_percent
        elif leg.stop_price is not None:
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
