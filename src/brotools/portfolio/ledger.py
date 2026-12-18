"""Budget ledger calculations (M1-T3).

The ledger is pure: it takes stored executions/budget entries and current
positions/orders and computes a USD budget view. Missing FX or price data is
reported as unknown rather than guessed.
"""

from collections.abc import Callable, Iterable, Iterator
from datetime import datetime
from decimal import Decimal

from brotools.broker.models import Instrument, InstrumentKind, Order, OrderStatus, Position, Side
from brotools.portfolio.models import BudgetEntry, BudgetEntryKind, BudgetView, StoredExecution

_WORKING_STATUSES = {
    OrderStatus.WORKING,
    OrderStatus.PENDING,
    OrderStatus.PENDING_CANCEL,
    # An inactive order still present in the open-order snapshot can be held
    # pending activation. A terminal rejection is reported separately.
    OrderStatus.INACTIVE,
}


def same_instrument(left: Instrument, right: Instrument) -> bool:
    """Match instruments by broker id when available, else symbol+currency."""
    if left.broker_id and right.broker_id:
        return left.broker_id == right.broker_id
    return left.symbol == right.symbol and left.currency == right.currency


def _signed_position_qty(instrument: Instrument, positions: list[Position]) -> Decimal:
    qty = Decimal("0")
    for position in positions:
        if same_instrument(position.instrument, instrument):
            qty += position.quantity
    return qty


def _exit_group(order: Order) -> tuple[str, str] | None:
    if order.parent_id:
        return ("parent", order.parent_id)
    if order.oca_group:
        return ("oca", order.oca_group)
    return None


def entry_order_groups(
    positions: Iterable[Position], orders: Iterable[Order],
) -> Iterator[list[tuple[Order, Decimal]]]:
    """Remaining shares that can open exposure, grouped by mutually exclusive legs."""
    positions = list(positions)
    working = {
        order.broker_order_id: order for order in orders
        if order.status in _WORKING_STATUSES and order.quantity > order.filled_quantity
    }
    groups: list[list[Order]] = []
    for order in sorted(working.values(), key=lambda item: item.broker_order_id):
        key = _exit_group(order)
        group = next((
            group for group in groups
            if key is not None and key == _exit_group(group[0])
            and order.side is group[0].side
            and same_instrument(order.instrument, group[0].instrument)
        ), None)
        if group is None:
            groups.append([order])
        else:
            group.append(order)

    exits: list[tuple[Order, Decimal]] = []
    # Allocate closing shares to recognized protective groups before standalone orders.
    for group in sorted(groups, key=lambda legs: _exit_group(legs[0]) is None):
        first = group[0]
        position_qty = _signed_position_qty(first.instrument, positions)
        close_capacity = position_qty if first.side is Side.SELL else -position_qty
        already_closing = sum((
            quantity for previous, quantity in exits
            if previous.side is first.side and same_instrument(first.instrument, previous.instrument)
        ), Decimal(0))
        capacity = max(Decimal(0), close_capacity - already_closing)
        remaining = []
        for order in group:
            quantity = order.quantity - order.filled_quantity
            parent = working.get(order.parent_id)
            if (
                parent is not None and parent.side is not order.side
                and same_instrument(parent.instrument, order.instrument)
            ):
                # Attached exits can use shares that the working parent will acquire.
                quantity = max(Decimal(0), quantity - (parent.quantity - parent.filled_quantity))
            remaining.append((order, quantity))
        exits.append((first, min(capacity, max(quantity for _, quantity in remaining))))
        entries = [
            (order, quantity - capacity)
            for order, quantity in remaining if quantity > capacity
        ]
        if entries:
            yield entries


def budget_totals(
    default_start_usd: Decimal,
    reset: BudgetEntry | None,
    adjustments: list[BudgetEntry],
    executions: list[StoredExecution],
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Return (starting, realized, adjustments_total, budget).

    ``starting`` is the reset amount when a reset exists, otherwise
    ``default_start_usd``. Realized PnL includes only executions with a known
    USD value (``realized_pnl_usd`` not None). When a reset exists, only
    fills strictly after the reset are counted. Adjustments at the same time
    are included only if the store says they were recorded after the reset.
    """
    starting = reset.amount_usd if reset is not None else default_start_usd
    realized = Decimal("0")
    for execution in executions:
        if reset is not None and execution.time <= reset.created_at:
            continue
        if execution.realized_pnl_usd is not None:
            realized += execution.realized_pnl_usd

    adjustments_total = Decimal("0")
    for entry in adjustments:
        if entry.kind is not BudgetEntryKind.ADJUSTMENT:
            continue
        if reset is not None and entry.created_at < reset.created_at:
            continue
        adjustments_total += entry.amount_usd

    budget = starting + realized + adjustments_total
    return starting, realized, adjustments_total, budget


def used_amounts(
    positions: list[Position],
    orders: list[Order],
    rates: Callable[[str], Decimal | None],
) -> tuple[Decimal, Decimal, bool]:
    """Return (position_cost_usd, order_reserve_usd, unknown).

    Position cost uses average cost (not market price): ``abs(qty) * average_cost * rate``.
    Order reserve counts working orders with remaining quantity that increase
    exposure. Shares that close an existing long or short do not reserve budget.
    The order price is ``limit_price`` else ``stop_price``; if neither is known
    the value is unknown and skipped. Missing FX rates also mark unknown and skip.
    """
    unknown = False
    position_cost = Decimal("0")
    for position in positions:
        rate = rates(position.instrument.currency)
        if rate is None or position.average_cost <= 0:
            unknown = True
            continue
        position_cost += abs(position.quantity) * position.average_cost * rate

    order_reserve = Decimal("0")
    for entries in entry_order_groups(positions, orders):
        group_reserve = Decimal(0)
        for order, remaining in entries:
            price = order.limit_price if order.limit_price is not None else order.stop_price
            rate = rates(order.instrument.currency)
            if price is None or rate is None or order.instrument.kind is InstrumentKind.OTHER:
                unknown = True
                continue
            group_reserve = max(group_reserve, remaining * price * rate)
        order_reserve += group_reserve

    return position_cost, order_reserve, unknown


def budget_view(
    *,
    default_start_usd: Decimal,
    reset: BudgetEntry | None,
    adjustments: list[BudgetEntry],
    executions: list[StoredExecution],
    positions: list[Position],
    orders: list[Order],
    rates: Callable[[str], Decimal | None],
    now: datetime,
) -> BudgetView:
    """Compute the full budget view.

    ``available_usd`` is ``budget_usd - used_usd`` and may be negative.
    ``unconverted_realized_count`` counts executions that have a realized PnL
    but no USD conversion, so the user can see the budget may be understated.
    """
    starting, realized, adjustments_total, budget = budget_totals(
        default_start_usd, reset, adjustments, executions
    )
    position_cost, order_reserve, unknown = used_amounts(positions, orders, rates)
    used = position_cost + order_reserve
    available = budget - used

    unconverted_realized_count = 0
    commissions: dict[str, Decimal] = {}
    for execution in executions:
        if reset is not None and execution.time <= reset.created_at:
            continue
        if execution.realized_pnl is not None and execution.realized_pnl_usd is None:
            unconverted_realized_count += 1
        if execution.commission_amount is not None and execution.commission_currency:
            currency = execution.commission_currency
            commissions[currency] = commissions.get(currency, Decimal(0)) + execution.commission_amount

    return BudgetView(
        starting_usd=starting,
        realized_pnl_usd=realized,
        adjustments_usd=adjustments_total,
        budget_usd=budget,
        used_usd=used,
        available_usd=available,
        open_position_cost_usd=position_cost,
        open_order_reserve_usd=order_reserve,
        negative_available=available < 0,
        unknown_order_value=unknown,
        unconverted_realized_count=unconverted_realized_count,
        as_of=now,
        commissions=commissions,
    )
