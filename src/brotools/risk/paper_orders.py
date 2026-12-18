"""Paper-only approval gates and loss-cancellation risk classification."""

from datetime import datetime, timedelta

from ..broker import AccountType, ConnectionState, Order, OrderStatus, Position, Side
from ..calendar.sessions import NEW_YORK, RegularSession
from ..common.settings import Settings
from ..portfolio.ledger import entry_order_groups, same_instrument
from ..portfolio.models import AccountView

MAX_PNL_AGE = timedelta(seconds=15)


def fresh_session_pnl(observed_at: datetime | None, session: RegularSession) -> bool:
    return (
        observed_at is not None and session.opens_at is not None
        and observed_at >= session.opens_at
        and observed_at.astimezone(NEW_YORK).date() == session.trading_date
        and timedelta(0) <= session.as_of - observed_at <= MAX_PNL_AGE
    )


def paper_order_gate(
    settings: Settings, account: AccountView, account_id: str, session: RegularSession,
) -> str | None:
    status, summary = account.connection, account.account
    if not settings.account.paper_order_verification:
        return "Paper order verification is disabled in the settings file"
    if (
        status.state is not ConnectionState.CONNECTED or status.message
        or status.account_type is not AccountType.PAPER or status.account_id != account_id
        or not account_id.startswith("D") or summary is None or summary.account_id != account_id
    ):
        return "The reviewed IBKR paper account is not connected"
    if account.stale:
        return account.stale_reason or "Waiting for a fresh, reconciled IBKR account snapshot"
    if session.block_reason:
        return session.block_reason
    if (
        not fresh_session_pnl(summary.daily_pnl_as_of, session)
        or account.risk.daily_pnl_usd is None
    ):
        return "Waiting for a fresh IBKR daily P&L observation from this US session"
    if account.risk.daily_loss_limit_exceeded:
        return "The daily loss limit has been reached"
    return None


def loss_cancellation_candidates(
    positions: list[Position], orders: list[Order],
) -> tuple[list[Order], tuple[str, ...]]:
    candidates, alerts = [], []
    for group in entry_order_groups(positions, orders):
        for order, opening_quantity in group:
            # An attached child can be protection even if account inputs are
            # insufficient to explain all of its shares.
            if order.parent_id:
                continue
            label = f"{order.instrument.symbol} entry {order.broker_order_id}"
            can_close_position = any(
                same_instrument(order.instrument, position.instrument)
                and ((position.quantity > 0) == (order.side is Side.SELL))
                for position in positions
            )
            if order.status is OrderStatus.PENDING_CANCEL:
                alerts.append(f"{label}: waiting for IBKR to confirm cancellation")
            elif (
                order.filled_quantity or not order.filled_quantity_known
                or opening_quantity != order.quantity or order.oca_group
                or can_close_position
                or not order.durable_order_id
                or order.status not in (OrderStatus.WORKING, OrderStatus.PENDING)
            ):
                alerts.append(f"{label}: review in TWS; automatic cancellation could affect protection")
            else:
                candidates.append(order)
    return candidates, tuple(alerts)
