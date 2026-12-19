"""Risk checks and sizing for a read-only manual paper bracket preview."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ..broker import (
    INSTRUMENT_SYMBOL_PATTERN, AccountType, ConnectionState, Instrument, PriceIncrement,
)
from ..calendar.sessions import RegularSession
from ..common.settings import FixedRates, Settings, TieredRates, check_warnings
from ..portfolio.commissions import estimate_us_commission
from ..portfolio.fx import rate_to_usd
from ..portfolio.ledger import entry_order_groups, same_instrument
from ..portfolio.models import AccountView
from .instruments import CANADIAN_LISTING_EXCHANGES, listing_block_reason

MAX_SHARES = 2_147_483_647
PreviewPrice = Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=8)]
PreviewPercent = Annotated[Decimal, Field(gt=0, lt=100, max_digits=10, decimal_places=8)]


class TradePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    symbol: Annotated[str, Field(pattern=INSTRUMENT_SYMBOL_PATTERN)]
    broker_id: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,17}$")]
    side: Literal["buy"] = "buy"
    entry_price: PreviewPrice
    stop_price: PreviewPrice
    target_price: PreviewPrice | None = None
    quantity: Annotated[int, Field(strict=True, gt=0, le=MAX_SHARES)] | None = None
    exit_type: Literal["fixed", "trailing"] = "fixed"
    trail_amount: PreviewPrice | None = None
    trail_percent: PreviewPercent | None = None

    @model_validator(mode="after")
    def check_exit(self):
        trails = (self.trail_amount is not None) + (self.trail_percent is not None)
        if self.exit_type == "fixed" and (self.target_price is None or trails):
            raise ValueError("A fixed bracket needs a profit target and no trail")
        if self.exit_type == "trailing" and (self.target_price is not None or trails != 1):
            raise ValueError("A trailing stop needs exactly one trail amount or percentage and no profit target")
        return self


class BracketTerms(BaseModel):
    """Reviewed terms, with no order references and no permission to submit."""

    model_config = ConfigDict(frozen=True)

    quantity: int
    entry_price: Decimal
    stop_price: Decimal
    target_price: Decimal | None = None
    entry_side: Literal["buy"] = "buy"
    entry_type: Literal["limit"] = "limit"
    entry_time_in_force: Literal["day"] = "day"
    exit_side: Literal["sell"] = "sell"
    stop_type: Literal["stop", "trailing_stop"] = "stop"
    target_type: Literal["limit"] | None = "limit"
    exit_time_in_force: Literal["gtc"] = "gtc"
    outside_regular_hours: Literal[False] = False
    trail_amount: Decimal | None = None
    trail_percent: Decimal | None = None


class TradeEstimate(BaseModel):
    model_config = ConfigDict(frozen=True)

    quantity: int
    entry_value_usd: Decimal
    entry_commission_usd: Decimal
    stop_commission_usd: Decimal
    target_commission_usd: Decimal | None = None
    loss_at_stop_usd: Decimal
    net_reward_usd: Decimal | None = None
    net_reward_to_risk: Decimal | None = None
    commission_plan: Literal["fixed", "tiered"]
    excludes: tuple[str, ...]

    @property
    def entry_capital_usd(self) -> Decimal:
        return self.entry_value_usd + self.entry_commission_usd


class ReviewRisk(BaseModel):
    model_config = ConfigDict(frozen=True)

    virtual_budget_usd: Decimal
    available_budget_usd: Decimal
    buying_power_usd: Decimal
    daily_pnl_usd: Decimal
    daily_loss_limit_usd: Decimal
    maximum_position_value_usd: Decimal
    risk_per_trade_usd: Decimal


class TradePreview(BaseModel):
    model_config = ConfigDict(frozen=True)

    as_of: AwareDatetime
    request: TradePreviewRequest
    account_id: str | None = None
    instrument: Instrument | None = None
    maximum_quantity: int | None = None
    estimate: TradeEstimate | None = None
    terms: BracketTerms | None = None
    block_reasons: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    risk: ReviewRisk | None = None


@dataclass(frozen=True)
class SizingLimits:
    available_budget_usd: Decimal
    buying_power_usd: Decimal
    position_value_usd: Decimal
    loss_at_stop_usd: Decimal

    def blocks(self, estimate: TradeEstimate) -> tuple[str, ...]:
        checks = (
            (estimate.entry_capital_usd, self.available_budget_usd, "Exceeds the available virtual budget"),
            (estimate.entry_capital_usd, self.buying_power_usd, "Exceeds IBKR buying power"),
            (estimate.entry_value_usd, self.position_value_usd, "Exceeds the maximum value of one position"),
            (estimate.loss_at_stop_usd, self.loss_at_stop_usd, "Exceeds the risk limit per trade"),
        )
        return tuple(message for value, limit, message in checks if value > limit)


def _estimate(
    trade: TradePreviewRequest, quantity: int, rates: FixedRates | TieredRates,
    plan: Literal["fixed", "tiered"],
) -> TradeEstimate:
    entry = estimate_us_commission(trade.entry_price, quantity, rates)
    stop = estimate_us_commission(trade.stop_price, quantity, rates)
    loss = (trade.entry_price - trade.stop_price) * quantity + entry + stop
    target = reward = None
    if trade.target_price is not None:
        target = estimate_us_commission(trade.target_price, quantity, rates)
        reward = (trade.target_price - trade.entry_price) * quantity - entry - target
    excluded = ("Regulatory fees", "Slippage and price gaps")
    if plan == "tiered":
        excluded += ("Exchange and clearing fees",)
    return TradeEstimate(
        quantity=quantity, entry_value_usd=trade.entry_price * quantity,
        entry_commission_usd=entry, stop_commission_usd=stop, target_commission_usd=target,
        loss_at_stop_usd=loss, net_reward_usd=reward,
        net_reward_to_risk=reward / loss if reward is not None else None,
        commission_plan=plan, excludes=excluded,
    )


def _maximum_quantity(
    trade: TradePreviewRequest, limits: SizingLimits, rates: FixedRates | TieredRates,
    plan: Literal["fixed", "tiered"],
) -> int:
    # All limits are crossed monotonically as share count rises, including fee minimums.
    price = trade.entry_price
    cap = min(limits.position_value_usd, limits.available_budget_usd, limits.buying_power_usd)
    upper = int(min(MAX_SHARES * price, max(Decimal(0), cap)) // price)
    low = 0
    while low < upper:
        candidate = (low + upper + 1) // 2
        if limits.blocks(_estimate(trade, candidate, rates, plan)):
            upper = candidate - 1
        else:
            low = candidate
    return low


def _price_blocks(
    trade: TradePreviewRequest, increments: tuple[PriceIncrement, ...],
) -> list[str]:
    blocks = []
    if trade.target_price is not None and not trade.stop_price < trade.entry_price < trade.target_price:
        blocks.append("For a long bracket, stop must be below entry and target above entry")
    if trade.exit_type == "trailing":
        distance = trade.trail_amount
        if distance is None:
            assert trade.trail_percent is not None
            distance = trade.entry_price * trade.trail_percent / 100
        if trade.entry_price - trade.stop_price < distance:
            blocks.append("Initial stop must be at least one configured trail below the entry limit")
        entry_band = next((band for band in reversed(increments) if trade.entry_price >= band.lower_edge), None)
        if trade.trail_amount is not None and entry_band and trade.trail_amount % entry_band.increment:
            blocks.append(f"Trail amount must follow the IBKR price increment of {entry_band.increment:f}")
    for name, price in (
        ("Entry", trade.entry_price), ("Stop", trade.stop_price), ("Target", trade.target_price),
    ):
        if price is None:
            continue
        band = next((band for band in reversed(increments) if price >= band.lower_edge), None)
        if band is None:
            blocks.append(f"{name} price has no verified IBKR price increment")
        elif (price - band.lower_edge) % band.increment:
            blocks.append(f"{name} price must follow the IBKR price increment of {band.increment:f}")
    return blocks


def _account_blocks(
    account: AccountView, instrument: Instrument | None, settings: Settings,
) -> list[str]:
    status = account.connection
    if status.state is not ConnectionState.CONNECTED:
        return ["Not connected to an IBKR paper account"]
    if status.account_type is not AccountType.PAPER or not (status.account_id or "").startswith("D"):
        return ["Only an IBKR paper account is allowed"]
    if account.stale or account.account is None or account.account.account_id != status.account_id:
        return [account.stale_reason or "Waiting for a fresh IBKR account snapshot"]

    blocks = []
    if account.budget.unknown_order_value or account.budget.unconverted_realized_count:
        blocks.append("Virtual budget is incomplete: exposure or realized results cannot be valued in USD")
    if account.risk.daily_pnl_usd is None:
        blocks.append("IBKR daily P&L in USD is unavailable")
    elif account.risk.daily_loss_limit_exceeded:
        blocks.append("The daily loss limit has been reached")

    candidates = [position.instrument for position in account.positions]
    candidates.extend(
        group[0][0].instrument for group in entry_order_groups(account.positions, account.orders)
    )
    exposure = []
    # Keep distinct qualified contracts separate even if an older broker row
    # identifies one of them only by symbol and currency.
    for item in sorted(candidates, key=lambda candidate: candidate.broker_id is None):
        if not any(same_instrument(item, known) for known in exposure):
            exposure.append(item)
    if instrument is not None and any(same_instrument(instrument, item) for item in exposure):
        blocks.append("This instrument already has an open position or pending entry")
    if len(exposure) >= settings.risk.max_open_positions:
        blocks.append("The maximum number of open positions and pending entries has been reached")
    return blocks


def assess_preview(
    trade: TradePreviewRequest, *,
    settings: Settings, account: AccountView, session: RegularSession,
    instrument: Instrument | None, increments: tuple[PriceIncrement, ...] = (),
    lookup_problem: str | None = None,
    entry_gate_reasons: tuple[str, ...] = (),
) -> TradePreview:
    """Apply the same checks for any caller, taking no broker or storage actions."""
    warnings = [warning.message for warning in check_warnings(settings)]
    blocks = _account_blocks(account, instrument, settings)
    blocks.extend(entry_gate_reasons)
    if session.block_reason:
        blocks.append(session.block_reason)
    if lookup_problem:
        blocks.append(lookup_problem)
    if instrument is not None:
        if settings.canada.block_api_orders and instrument.exchange in CANADIAN_LISTING_EXCHANGES:
            blocks.append("Canadian marketplace API orders are blocked by configuration")
        if reason := listing_block_reason(instrument):
            blocks.append(reason)
        elif instrument.currency != "USD":
            blocks.append("US trade commission estimates require a USD-denominated listing")
        elif not lookup_problem:
            blocks.extend(_price_blocks(trade, increments))
    elif not lookup_problem:
        blocks.append("Select an exact contract ID from IBKR instrument lookup")

    summary = account.account
    rate = rate_to_usd(summary.base_currency, summary) if summary is not None else None
    if summary is not None and rate is None:
        blocks.append("IBKR buying power cannot be converted to USD")
    if blocks or summary is None or rate is None:
        return TradePreview(
            as_of=session.as_of, request=trade, account_id=account.connection.account_id, instrument=instrument,
            block_reasons=tuple(blocks), warnings=tuple(warnings),
        )

    budget = account.budget.budget_usd
    limits = SizingLimits(
        available_budget_usd=account.budget.available_usd,
        buying_power_usd=summary.buying_power * rate,
        position_value_usd=budget * Decimal(str(settings.risk.max_position_pct)) / 100,
        loss_at_stop_usd=budget * Decimal(str(settings.risk.risk_per_trade_pct)) / 100,
    )
    plan = settings.commissions.plan
    rates = settings.commissions.us.fixed if plan == "fixed" else settings.commissions.us.tiered
    maximum = _maximum_quantity(trade, limits, rates, plan)
    quantity = trade.quantity if trade.quantity is not None else maximum
    estimate = _estimate(trade, quantity, rates, plan) if quantity else None
    blocks.extend(limits.blocks(estimate or _estimate(trade, 1, rates, plan)))
    if estimate is not None:
        gross_risk = (trade.entry_price - trade.stop_price) * quantity
        costs = estimate.entry_commission_usd + max(
            estimate.stop_commission_usd, estimate.target_commission_usd or Decimal(0),
        )
        threshold = Decimal(str(settings.commissions.cost_warning_pct_of_risk))
        if costs * 100 > gross_risk * threshold:
            warnings.append(f"Estimated round-trip commissions exceed {threshold:g}% of gross risk")

    terms = None
    if quantity and not blocks:
        terms = BracketTerms(
            quantity=quantity, entry_price=trade.entry_price,
            stop_price=trade.stop_price, target_price=trade.target_price,
            stop_type="trailing_stop" if trade.exit_type == "trailing" else "stop",
            target_type="limit" if trade.target_price is not None else None,
            trail_amount=trade.trail_amount, trail_percent=trade.trail_percent,
        )
    return TradePreview(
        as_of=session.as_of, request=trade, account_id=account.connection.account_id,
        instrument=instrument, maximum_quantity=maximum,
        estimate=estimate, terms=terms, block_reasons=tuple(blocks), warnings=tuple(warnings),
        risk=ReviewRisk(
            virtual_budget_usd=budget, available_budget_usd=limits.available_budget_usd,
            buying_power_usd=limits.buying_power_usd, daily_pnl_usd=account.risk.daily_pnl_usd,
            daily_loss_limit_usd=account.risk.daily_loss_limit_usd,
            maximum_position_value_usd=limits.position_value_usd,
            risk_per_trade_usd=limits.loss_at_stop_usd,
        ),
    )
