"""Calculate informational position risk and daily loss (M1-T3)."""

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal

from ..broker import AccountSummary, Order, OrderStatus, OrderType, Position, Side
from .ledger import same_instrument
from .models import PositionRiskView, RiskView

ZERO = Decimal(0)
STOP_TYPES = {OrderType.STOP, OrderType.STOP_LIMIT, OrderType.TRAILING_STOP}


def position_risk(
    position: Position, orders: list[Order], rate: Decimal | None
) -> PositionRiskView:
    quantity = abs(position.quantity)
    direction = 1 if position.quantity > 0 else -1
    exit_side = Side.SELL if direction == 1 else Side.BUY
    market = position.market_price
    market_usd = market * rate if market is not None and rate is not None else None
    value = quantity * market_usd if market_usd is not None else None
    if value is None and position.market_value is not None and rate is not None:
        value = abs(position.market_value) * rate

    stops = [
        order for order in orders
        if order.status in (OrderStatus.WORKING, OrderStatus.PENDING_CANCEL)
        and order.order_type in STOP_TYPES
        and order.side is exit_side
        and order.quantity > order.filled_quantity
        and same_instrument(order.instrument, position.instrument)
    ]
    # The nearest trigger covers its own remaining shares first. Any shares
    # left without a priced stop carry their whole current market value at risk.
    priced = sorted(
        (stop for stop in stops if stop.stop_price is not None),
        key=lambda stop: (-direction * stop.stop_price, stop.broker_order_id),
    )
    first = priced[0] if priced else (stops[0] if stops else None)
    remaining = quantity
    loss = ZERO
    messages = []
    counted_groups: set[str] = set()
    if market is not None:
        for stop in priced:
            if stop.oca_group in counted_groups:
                continue
            covered = min(remaining, stop.quantity - stop.filled_quantity)
            distance = direction * (market - stop.stop_price)
            if distance < 0:
                # An already breached trigger does not establish protection.
                messages.append("A working stop has already been crossed")
                continue
            loss += covered * distance
            if stop.oca_group:
                counted_groups.add(stop.oca_group)
            remaining -= covered
            if remaining == 0:
                break

    risk_usd = None
    kind = "stop_distance"
    if not priced or (market is not None and remaining == quantity):
        kind = "no_stop_whole_value"
        risk_usd = value
        messages.append("No usable priced stop; whole position value is at risk")
    elif market is None or rate is None:
        kind = "missing_price"
    else:
        risk_usd = (loss + remaining * market) * rate
        if remaining:
            messages.append("Shares without a priced stop count at their full value")
    if risk_usd is None:
        messages.append("Market price or exchange rate unavailable")

    return PositionRiskView(
        instrument=position.instrument, quantity=position.quantity,
        market_price_usd=market_usd, position_value_usd=value,
        stop_broker_order_id=first.broker_order_id if first else None,
        stop_price=first.stop_price if first else None,
        risk_usd=risk_usd, risk_kind=kind, flagged=bool(messages),
        message="; ".join(messages) or None,
    )


def risk_view(
    *,
    positions: list[Position],
    orders: list[Order],
    summary: AccountSummary | None,
    budget_usd: Decimal,
    daily_loss_limit_pct: Decimal,
    rates: Callable[[str], Decimal | None],
    now: datetime,
) -> RiskView:
    risks = tuple(
        position_risk(position, orders, rates(position.instrument.currency))
        for position in positions
    )
    daily = None
    if summary and summary.daily_pnl is not None:
        rate = rates(summary.base_currency)
        if rate is not None:
            daily = summary.daily_pnl * rate
    limit = max(ZERO, budget_usd) * daily_loss_limit_pct / 100
    return RiskView(
        positions=risks,
        total_open_risk_usd=sum((row.risk_usd or ZERO for row in risks), ZERO),
        positions_without_stop=sum(row.risk_kind == "no_stop_whole_value" for row in risks),
        daily_pnl_usd=daily, daily_loss_limit_usd=limit,
        daily_loss_limit_used_pct=(
            max(ZERO, -daily) * 100 / budget_usd
            if daily is not None and budget_usd > 0 else None
        ),
        daily_loss_limit_exceeded=daily is not None and daily < 0 and -daily >= limit,
        as_of=now,
    )
