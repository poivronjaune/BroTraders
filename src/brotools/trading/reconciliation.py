"""Reconcile broker observations and carry daily entry lockouts across restarts."""

from decimal import Decimal

from ..broker import Order, OrderStatus, Position, Side
from ..calendar.sessions import RegularSession
from ..journal.models import LossLockout
from ..journal.store import JournalStore
from ..portfolio.ledger import same_instrument
from ..portfolio.models import RiskView
from ..portfolio.risk import STOP_TYPES


def protection_alerts(positions: list[Position], orders: list[Order]) -> tuple[str, ...]:
    alerts = []
    for position in positions:
        side = Side.SELL if position.quantity > 0 else Side.BUY
        coverage: dict[str, Decimal] = {}
        for order in orders:
            if (
                order.side is side and order.order_type in STOP_TYPES
                and order.status is OrderStatus.WORKING
                and same_instrument(order.instrument, position.instrument)
            ):
                if order.stop_price is not None and position.market_price is not None:
                    crossed = (
                        order.stop_price > position.market_price if side is Side.SELL
                        else order.stop_price < position.market_price
                    )
                    if crossed:
                        continue
                key = f"oca:{order.oca_group}" if order.oca_group else f"order:{order.broker_order_id}"
                remaining = order.quantity - order.filled_quantity
                coverage[key] = max(coverage.get(key, Decimal(0)), remaining)
        protected = sum(coverage.values(), Decimal(0))
        if protected != abs(position.quantity):
            alerts.append(
                f"{position.instrument.symbol}: working stops cover {protected:g} "
                f"of {abs(position.quantity):g} shares"
            )
    return tuple(alerts)


def observe_daily_loss(
    store: JournalStore, account_id: str, risk: RiskView, session: RegularSession,
) -> bool:
    # M2 only trades during a regular session. Do not mistake a pre-open
    # broker cache from yesterday for today's first daily P&L observation.
    if session.block_reason is None and risk.daily_loss_limit_exceeded and risk.daily_pnl_usd is not None:
        return store.latch_loss(LossLockout(
            account_id=account_id, trading_date=session.trading_date, triggered_at=session.as_of,
            daily_pnl_usd=risk.daily_pnl_usd, limit_usd=risk.daily_loss_limit_usd,
        ))
    return False
