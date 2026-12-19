"""M2-T2: pure preview checks using the real portfolio calculations."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from brotools.broker import (
    AccountSummary, AccountType, ConnectionState, ConnectionStatus, CurrencyBalance,
    Instrument, InstrumentKind, Order, OrderStatus, OrderType, Position, PriceIncrement, Side,
)
from brotools.calendar import Clock
from brotools.calendar.sessions import us_regular_session
from brotools.common.settings import (
    CanadaSettings, CommissionSettings, RiskSettings, Settings,
)
from brotools.portfolio.service import PortfolioService
from brotools.portfolio.store import PortfolioStore
from brotools.risk.preview import TradePreviewRequest, assess_preview

NOW = datetime(2026, 12, 18, 15, tzinfo=UTC)
STOCK = Instrument(
    symbol="TEST", broker_id="1", currency="USD", kind=InstrumentKind.STOCK, exchange="NASDAQ",
)
OTHER = STOCK.model_copy(update={"symbol": "ELSE", "broker_id": "2"})
TICKS = (PriceIncrement(lower_edge=D(0), increment=D("0.01")),)
PAPER = ConnectionStatus(
    state=ConnectionState.CONNECTED, account_type=AccountType.PAPER, account_id="DU1",
)
TRADE = TradePreviewRequest(
    symbol="TEST", broker_id="1", entry_price="50", stop_price="49", target_price="52",
)


class FixedClock(Clock):
    def now(self):
        return NOW

    async def sleep_until(self, moment):
        raise NotImplementedError


@pytest.fixture
def preview(tmp_path):
    with PortfolioStore(tmp_path / "portfolio.db") as store:
        def check(
            *, trade=TRADE, settings=Settings(), instrument=STOCK, increments=TICKS,
            positions=(), orders=(), stale_reason=None, connection=PAPER,
            daily_pnl=D(0), buying_power=D(50_000), base_currency="USD", balances=(),
            session=us_regular_session(FixedClock()),
        ):
            summary = AccountSummary(
                account_id="DU1", base_currency=base_currency, net_liquidation=D(50_000),
                total_cash=D(50_000), buying_power=buying_power, daily_pnl=daily_pnl,
                balances=balances, as_of=NOW,
            )
            account = PortfolioService(store, settings, FixedClock()).account_view(
                connection=connection, summary=summary, positions=list(positions),
                orders=list(orders), stale_reason=stale_reason,
            )
            return assess_preview(
                trade, settings=settings, account=account, session=session,
                instrument=instrument, increments=increments,
            )
        yield check


def working_order(instrument, *, order_type=OrderType.LIMIT, limit_price=D(25), **kwargs):
    return Order(
        broker_order_id="10", instrument=instrument, side=Side.BUY, quantity=D(10),
        status=OrderStatus.WORKING, order_type=order_type, limit_price=limit_price,
        updated_at=NOW, **kwargs,
    )


def test_default_sizing_and_costs_use_the_same_reviewed_quantity(preview):
    result = preview()
    assert not result.block_reasons
    assert result.maximum_quantity == 40  # $2,000 / $50 position cap
    assert result.terms.quantity == 40
    assert (result.terms.entry_type, result.terms.stop_type, result.terms.exit_time_in_force) == (
        "limit", "stop", "gtc",
    )
    assert result.terms.outside_regular_hours is False
    assert result.estimate.entry_value_usd == D(2000)
    assert result.estimate.loss_at_stop_usd == D(42)
    assert result.estimate.net_reward_usd == D(78)
    assert result.estimate.net_reward_to_risk == D(78) / D(42)


@pytest.mark.parametrize("trail", [{"trail_amount": "2"}, {"trail_percent": "4"}])
def test_trailing_sizes_from_initial_stop_without_a_target(preview, trail):
    trade = TradePreviewRequest.model_validate({
        **TRADE.model_dump(), "exit_type": "trailing", "target_price": None, "stop_price": "48", **trail,
    })
    result = preview(trade=trade)
    assert result.maximum_quantity == 24
    assert result.terms.stop_type == "trailing_stop"
    assert result.terms.target_price is result.terms.target_type is None
    for key, value in trail.items():
        assert getattr(result.terms, key) == D(value)
    assert result.estimate.loss_at_stop_usd == D(50)
    assert result.estimate.target_commission_usd is result.estimate.net_reward_usd is None
    assert result.estimate.net_reward_to_risk is None


@pytest.mark.parametrize("change", [
    {"trail_amount": None},
    {"trail_percent": "1"},
    {"trail_amount": "0"},
    {"exit_type": "fixed", "target_price": "52"},
    {"target_price": "52"},
    {"trail_amount": None, "trail_percent": "100"},
])
def test_mixed_or_invalid_trailing_inputs_are_rejected(change):
    with pytest.raises(ValidationError):
        TradePreviewRequest.model_validate({
            **TRADE.model_dump(), "exit_type": "trailing", "target_price": None,
            "trail_amount": "1", **change,
        })


def test_trail_offset_and_initial_stop_are_checked_against_price_rules(preview):
    trade = TradePreviewRequest.model_validate({
        **TRADE.model_dump(), "exit_type": "trailing", "target_price": None, "trail_amount": "1.015",
    })
    result = preview(trade=trade)
    assert any("at least one configured trail" in reason for reason in result.block_reasons)
    assert any("Trail amount must follow" in reason for reason in result.block_reasons)
    assert result.terms is None


def test_per_trade_risk_includes_stop_and_entry_costs_at_the_limit(preview):
    trade = TRADE.model_copy(update={"stop_price": D(48)})
    assert preview(trade=trade).maximum_quantity == 24  # 24 * $2 + $2 = $50
    result = preview(trade=trade.model_copy(update={"quantity": 25}))
    assert "Exceeds the risk limit per trade" in result.block_reasons
    assert result.maximum_quantity == 24
    assert result.estimate.loss_at_stop_usd == D(52)
    assert result.terms is None


def test_smaller_share_quantity_is_allowed_with_a_cost_warning(preview):
    result = preview(trade=TRADE.model_copy(update={"quantity": 5}))
    assert result.terms.quantity == 5
    assert result.estimate.loss_at_stop_usd == D(7)
    assert any("commissions exceed" in warning for warning in result.warnings)
    equal = preview(trade=TRADE.model_copy(update={"quantity": 20}))
    assert not equal.warnings  # exactly 10%, not above


def test_tiered_and_advisory_settings_are_used(preview):
    settings = Settings(
        commissions=CommissionSettings(plan="tiered"),
        risk=RiskSettings(risk_per_trade_pct=3.0),
    )
    result = preview(settings=settings, trade=TRADE.model_copy(update={"quantity": 5}))
    assert result.estimate.entry_commission_usd == D("0.35")
    assert "Exchange and clearing fees" in result.estimate.excludes
    assert any("above the warning limit" in warning for warning in result.warnings)


def test_armed_partial_fill_reserves_remaining_cash_and_counts_one_slot(preview):
    position = Position(instrument=OTHER, quantity=D(5), average_cost=D(450))
    parent = working_order(OTHER, limit_price=D(450), filled_quantity=D(5))
    result = preview(positions=[position], orders=[parent], settings=Settings(
        risk=RiskSettings(max_open_positions=2),
    ))
    assert result.maximum_quantity == 9  # $500 available, $501 required for 10 shares
    assert result.terms.quantity == 9


@pytest.mark.parametrize("working", [True, False])
def test_same_instrument_already_armed_or_held(preview, working):
    position = Position(instrument=STOCK, quantity=D(1), average_cost=D(50))
    result = preview(orders=[working_order(STOCK)] if working else (),
                     positions=() if working else [position])
    assert "This instrument already has an open position or pending entry" in result.block_reasons
    assert result.terms is None


def test_tws_armed_order_can_fill_the_last_slot(preview):
    settings = Settings(risk=RiskSettings(max_open_positions=1))
    result = preview(orders=[working_order(OTHER)], settings=settings)
    assert any("maximum number" in reason for reason in result.block_reasons)
    assert result.terms is None


def test_missing_exposure_and_daily_pnl_cannot_produce_an_executable_preview(preview):
    order = working_order(OTHER, order_type=OrderType.MARKET, limit_price=None)
    result = preview(orders=[order], daily_pnl=None)
    assert any("Virtual budget is incomplete" in reason for reason in result.block_reasons)
    assert "IBKR daily P&L in USD is unavailable" in result.block_reasons
    assert result.maximum_quantity is result.terms is None


def test_daily_loss_and_buying_power_use_ibkr_fx(preview):
    balances = (CurrencyBalance(currency="USD", cash=D(0), rate_to_base=D("1.5")),)
    assert "The daily loss limit has been reached" in preview(
        daily_pnl=D(-225), base_currency="CAD", balances=balances,
    ).block_reasons
    result = preview(base_currency="CAD", balances=balances, buying_power=D(151))
    assert result.maximum_quantity == 1  # $100.67 < $101 required for two
    result = preview(base_currency="CAD")
    assert "IBKR buying power cannot be converted to USD" in result.block_reasons


@pytest.mark.parametrize("blocked_by_setting", [True, False])
def test_canadian_override_does_not_expand_us_scope(preview, blocked_by_setting):
    canada = STOCK.model_copy(update={"exchange": "TSE", "currency": "CAD"})
    settings = Settings(canada=CanadaSettings(block_api_orders=blocked_by_setting))
    result = preview(instrument=canada, settings=settings)
    assert "TSE is not a supported US primary listing exchange" in result.block_reasons
    config_block = "Canadian marketplace API orders are blocked by configuration"
    assert (config_block in result.block_reasons) is blocked_by_setting
    assert result.terms is None


def test_rule_band_and_bracket_geometry(preview):
    increments = (
        PriceIncrement(lower_edge=D(0), increment=D("0.01")),
        PriceIncrement(lower_edge=D(50), increment=D("0.05")),
    )
    trade = TRADE.model_copy(update={"entry_price": D("50.01"), "stop_price": D(51)})
    result = preview(trade=trade, increments=increments)
    assert any("stop must be below" in reason for reason in result.block_reasons)
    assert any("Entry price must follow" in reason for reason in result.block_reasons)
    assert result.terms is None
    assert preview(increments=()).terms is None
    assert preview(increments=increments).terms is not None


def test_closed_session_stale_snapshot_and_nonpaper_are_blocked(preview):
    class AfterClose(FixedClock):
        def now(self):
            return NOW + timedelta(hours=7)

    assert "Outside the US regular session" in preview(
        session=us_regular_session(AfterClose()),
    ).block_reasons
    assert "Orders are stale" in preview(stale_reason="Orders are stale").block_reasons
    assert "Only an IBKR paper account is allowed" in preview(
        connection=PAPER.model_copy(update={"account_type": AccountType.LIVE}),
    ).block_reasons
