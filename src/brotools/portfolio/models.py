"""Portfolio data: budget, risk and account views (M1-T3).

These types are the platform's own. No ``ib_async`` type appears here.
Money and rates are ``Decimal``. Every time carries a time zone.
"""

from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from brotools.broker.models import (
    AccountSummary,
    ConnectionStatus,
    Instrument,
    Order,
    Position,
    Side,
)


class _Model(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, allow_inf_nan=False
    )


class BudgetEntryKind(StrEnum):
    RESET = "reset"
    ADJUSTMENT = "adjustment"


class BudgetEntry(_Model):
    entry_id: str
    kind: BudgetEntryKind
    amount_usd: Decimal
    note: str = ""
    created_at: AwareDatetime


class StoredExecution(_Model):
    execution_id: str
    broker_order_id: str
    reference: str | None
    account_id: str
    instrument: Instrument
    side: Side
    quantity: Decimal
    price: Decimal
    currency: str
    time: AwareDatetime
    commission_amount: Decimal | None = None
    commission_currency: str | None = None
    realized_pnl: Decimal | None = None
    realized_pnl_usd: Decimal | None = None
    fx_rate_to_usd: Decimal | None = None
    fx_time: AwareDatetime | None = None
    status: Literal["fill_only", "complete"] = "fill_only"
    updated_at: AwareDatetime
    correction_group: str | None = None
    revision: int = 0
    durable_order_id: str | None = None


class BudgetView(_Model):
    starting_usd: Decimal
    realized_pnl_usd: Decimal
    adjustments_usd: Decimal
    budget_usd: Decimal
    used_usd: Decimal
    available_usd: Decimal
    open_position_cost_usd: Decimal
    open_order_reserve_usd: Decimal
    negative_available: bool
    unknown_order_value: bool
    unconverted_realized_count: int
    as_of: AwareDatetime
    commissions: dict[str, Decimal] = Field(default_factory=dict)


class PositionRiskView(_Model):
    instrument: Instrument
    quantity: Decimal
    market_price_usd: Decimal | None
    position_value_usd: Decimal | None
    stop_broker_order_id: str | None
    stop_price: Decimal | None
    risk_usd: Decimal | None
    risk_kind: Literal["stop_distance", "no_stop_whole_value", "missing_price"]
    flagged: bool
    message: str | None = None


class RiskView(_Model):
    positions: tuple[PositionRiskView, ...]
    total_open_risk_usd: Decimal
    positions_without_stop: int
    daily_pnl_usd: Decimal | None
    daily_loss_limit_usd: Decimal
    daily_loss_limit_used_pct: Decimal | None
    daily_loss_limit_exceeded: bool
    as_of: AwareDatetime


class AccountView(_Model):
    as_of: AwareDatetime
    broker_updated_at: AwareDatetime | None
    stale: bool
    stale_reason: str | None
    connection: ConnectionStatus
    account: AccountSummary | None
    positions: tuple[Position, ...]
    orders: tuple[Order, ...]
    budget: BudgetView
    risk: RiskView
    warnings: tuple[str, ...] = ()
