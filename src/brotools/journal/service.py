"""Journal queries over proposals, order events and canonical portfolio fills."""

from datetime import date
from decimal import Decimal

from ..broker import Order, OrderStatus
from .models import JournalOverview, LegRole, TradeJournal
from .store import JournalStore


def overview(
    store: JournalStore, account_id: str, trading_date: date, limit: int, offset: int,
) -> JournalOverview:
    reconciled_at, alerts = store.snapshot(account_id)
    if store.reservation(account_id):
        alerts += ("An app submission still has an unconfirmed entry reservation",)

    latest_external: dict[str, Order] = {}
    for order in store.order_events(account_id):
        if order.durable_order_id and store.activity_proposal_id(account_id, order) is None:
            latest_external[order.durable_order_id] = order
    external_fills = [
        fill for fill in store.portfolio.list_executions(account_id=account_id)
        if store.activity_proposal_id(account_id, fill) is None
    ]
    return JournalOverview(
        account_id=account_id, proposals=tuple(
            proposal.summary() for proposal in store.proposals(account_id, limit, offset)
        ),
        external_orders=sorted(
            latest_external.values(), key=lambda order: order.updated_at, reverse=True,
        )[offset:offset + limit],
        external_fills=list(reversed(external_fills))[offset:offset + limit],
        daily_loss_lockout=store.loss_lockout(account_id, trading_date),
        reconciled_at=reconciled_at, alerts=alerts,
    )


def trade_details(store: JournalStore, account_id: str, proposal_id: str) -> TradeJournal | None:
    proposal = store.proposal(account_id, proposal_id)
    if proposal is None:
        return None
    orders = tuple(
        order for order in store.order_events(account_id)
        if store.activity_proposal_id(account_id, order) == proposal_id
    )
    fills = tuple(
        fill for fill in store.portfolio.list_executions(account_id=account_id)
        if store.activity_proposal_id(account_id, fill) == proposal_id
    )
    commissions: dict[str, Decimal] = {}
    for fill in fills:
        if fill.commission_amount is not None and fill.commission_currency:
            code = fill.commission_currency
            commissions[code] = commissions.get(code, Decimal(0)) + fill.commission_amount
    realized = [fill.realized_pnl_usd for fill in fills if fill.realized_pnl_usd is not None]
    role_by_ref = {leg.reference: leg.role for leg in proposal.legs}
    role_by_id = {leg.durable_order_id: leg.role for leg in proposal.legs if leg.durable_order_id}
    filled_by_role: dict[LegRole | None, Decimal] = {}
    for fill in fills:
        role = role_by_id.get(fill.durable_order_id) or role_by_ref.get(fill.reference)
        filled_by_role[role] = filled_by_role.get(role, Decimal(0)) + fill.quantity
    history_incomplete = proposal.reservation_active or any(
        (order.quantity if order.status is OrderStatus.FILLED else order.filled_quantity) > filled_by_role.get(
            role_by_id.get(order.durable_order_id) or role_by_ref.get(order.reference), Decimal(0),
        ) for order in orders
    )
    return TradeJournal(
        proposal=proposal, order_events=orders, fills=fills, notes=store.notes(account_id, proposal_id),
        commissions_by_currency=commissions, known_net_realized_pnl_usd=sum(realized) if realized else None,
        pending_commission_count=sum(fill.commission_amount is None for fill in fills),
        unconverted_result_count=sum(
            fill.realized_pnl is not None and fill.realized_pnl_usd is None for fill in fills
        ),
        history_incomplete=history_incomplete,
    )
