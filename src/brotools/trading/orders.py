"""Submit a durably approved bracket and enforce a paper daily-loss latch."""

from datetime import datetime

from ..broker import (
    BracketRequest, Broker, BrokerError, Order, OrderNotSentError, OrderRequest, OrderStatus,
    OrderType, Position, Side, TimeInForce,
)
from ..journal.models import ClaimResult, LegRole, LossLockout, Proposal
from ..journal.store import JournalStore
from ..risk.paper_orders import loss_cancellation_candidates


def approved_bracket(proposal: Proposal) -> BracketRequest:
    approval = proposal.approval
    assert approval is not None and approval.review.instrument is not None and approval.review.terms is not None
    terms = approval.review.terms
    refs = {leg.role: leg.reference for leg in proposal.legs}
    shared = {"instrument": approval.review.instrument, "quantity": terms.quantity}
    return BracketRequest(
        entry=OrderRequest(
            **shared, reference=refs[LegRole.ENTRY], side=Side.BUY, order_type=OrderType.LIMIT,
            limit_price=terms.entry_price, time_in_force=TimeInForce.DAY,
        ),
        stop_loss=OrderRequest(
            **shared, reference=refs[LegRole.STOP], side=Side.SELL, order_type=OrderType(terms.stop_type),
            stop_price=terms.stop_price, time_in_force=TimeInForce.GTC,
            trail_amount=terms.trail_amount, trail_percent=terms.trail_percent,
        ),
        take_profit=OrderRequest(
            **shared, reference=refs[LegRole.TARGET], side=Side.SELL, order_type=OrderType.LIMIT,
            limit_price=terms.target_price, time_in_force=TimeInForce.GTC,
        ) if terms.target_price is not None else None,
    )


async def submit_claim(broker: Broker, journal: JournalStore, claim: ClaimResult) -> Proposal:
    proposal = claim.proposal
    if not claim.won:
        return proposal
    try:
        orders = await broker.place_bracket(approved_bracket(proposal), account_id=proposal.account_id)
    except BrokerError as error:
        journal.mark_submission_problem(
            proposal.account_id, proposal.proposal_id, str(error),
            definitely_not_sent=isinstance(error, OrderNotSentError),
        )
    else:
        for order in orders:
            journal.record_order(proposal.account_id, order)
    saved = journal.proposal(proposal.account_id, proposal.proposal_id)
    assert saved is not None
    return saved


async def enforce_daily_loss(
    broker: Broker, journal: JournalStore, lockout: LossLockout,
    positions: list[Position], orders: list[Order], now: datetime,
) -> tuple[str, ...]:
    candidates, manual = loss_cancellation_candidates(positions, orders)
    for order in candidates:
        if not journal.reserve_loss_cancel(lockout, order, now):
            continue
        try:
            await broker.cancel_order(order, account_id=lockout.account_id)
        except BrokerError as error:
            journal.mark_cancel_problem(lockout, order, str(error))

    attempted = journal.loss_cancellations(lockout)
    if not attempted:
        return manual
    terminal = {
        order.durable_order_id: order for order in journal.order_events(lockout.account_id)
        if order.status.is_done and order.durable_order_id
    }
    confirmations = []
    for attempt in attempted:
        label = f"{attempt.symbol} entry {attempt.durable_order_id}"
        state = terminal.get(attempt.durable_order_id)
        if state is not None and (state.status is OrderStatus.FILLED or state.filled_quantity):
            confirmations.append(f"{label}: filled all or in part before cancellation; confirm stop coverage in TWS")
        elif state is not None and state.status is OrderStatus.CANCELLED and not state.filled_quantity_known:
            confirmations.append(f"{label}: cancelled, but fill quantity was not reported; review in TWS")
        elif state is None:
            detail = attempt.problem or "IBKR has not confirmed cancellation"
            confirmations.append(f"{label}: {detail}; review in TWS")
    return (*manual, *confirmations)
