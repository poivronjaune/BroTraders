"""M1-T3: portfolio calculations and persistence using real SQLite."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from brotools.broker import (
    AccountSummary, Commission, CurrencyBalance, Execution, Instrument,
    InstrumentKind, Order, OrderStatus, OrderType, Position, Side,
)
from brotools.calendar import Clock
from brotools.common.settings import Settings
from brotools.portfolio.fx import rate_to_usd
from brotools.portfolio.models import BudgetEntryKind
from brotools.portfolio.service import PortfolioService
from brotools.portfolio.store import PortfolioStore

NOW = datetime(2026, 12, 17, tzinfo=UTC)
STOCK = Instrument(symbol="TEST", currency="USD", kind=InstrumentKind.STOCK)
D = Decimal


class FixedClock(Clock):
    def now(self):
        return NOW

    async def sleep_until(self, moment):
        raise NotImplementedError


def summary(usd_rate="1.5", daily_pnl="-225"):
    return AccountSummary(
        account_id="DU1", base_currency="CAD", net_liquidation=D("5000"),
        total_cash=D("5000"), buying_power=D("5000"), daily_pnl=D(daily_pnl),
        balances=(CurrencyBalance(currency="USD", cash=D(0), rate_to_base=D(usd_rate)),),
        as_of=NOW,
    )


def fill(execution_id="fill-1", **values):
    return Execution(
        execution_id=execution_id, broker_order_id="1", instrument=STOCK,
        side=Side.SELL, quantity=D(10), price=D(25),
        time=NOW + timedelta(seconds=1), **values,
    )


def commission(execution_id="fill-1", realized="30"):
    return Commission(
        execution_id=execution_id, amount=D("1.25"), currency="CAD",
        realized_pnl=D(realized),
    )


def order(order_id, side, quantity, **values):
    return Order(
        broker_order_id=order_id, side=side, quantity=D(quantity),
        instrument=STOCK, updated_at=NOW, status=OrderStatus.WORKING,
        **values,
    )


@pytest.fixture
def service(tmp_path):
    with PortfolioStore(tmp_path / "portfolio.db") as store:
        yield PortfolioService(store, Settings(), FixedClock())


def budget(service, positions=(), orders=()):
    return service.budget_view(summary=summary(), positions=list(positions), orders=list(orders))


@pytest.mark.parametrize("report_first", [True, False])
def test_closing_fill_counts_once_and_exchange_rate_is_saved(service, report_first):
    events = [commission(), fill()]
    if not report_first:
        events.reverse()
    for event in events:
        service.on_broker_event(event)
    assert budget(service).unconverted_realized_count == 1
    service.sync(summary=summary(), executions=[fill(commission=commission())])
    service.sync(summary=summary("2"), executions=[fill(commission=commission())])
    service.on_broker_event(commission())

    with PortfolioStore(service.store.path) as reopened:
        saved = PortfolioService(reopened, Settings(), FixedClock())
        assert budget(saved).budget_usd == D(5020)
        assert budget(saved).commissions == {"CAD": D("1.25")}
        assert len(reopened.list_executions()) == 1


def test_reset_keeps_open_cost_and_excludes_earlier_adjustment(service):
    service.store.add_entry(BudgetEntryKind.ADJUSTMENT, D(20), "", NOW - timedelta(seconds=1))
    service.reset("Fresh start")
    service.sync(summary=summary(), executions=[fill(commission=commission())])
    position = Position(instrument=STOCK, quantity=D(5), average_cost=D(20), market_price=D(30))
    result = budget(service, [position])
    assert result.adjustments_usd == 0
    assert result.budget_usd == D(5020)
    assert result.available_usd == D(4920)
    assert service.store.last_reset().note == "Fresh start"
    with pytest.raises(ValueError, match="zero"):
        service.adjust(D(0))


def test_correction_replaces_result_without_counting_both(service):
    service.sync(summary=summary(), executions=[
        fill("new", commission=commission("new", "15"), correction_group="group", revision=2),
        fill("old", commission=commission("old"), correction_group="group", revision=1),
    ])
    assert budget(service).budget_usd == D(5010)
    assert budget(service).commissions == {"CAD": D("1.25")}


def test_early_commission_retains_its_rate_when_embedded_report_arrives(service):
    service.on_broker_event(summary("1.5"))
    service.on_broker_event(commission())
    service.sync(summary=summary("2"), executions=[fill(commission=commission())])
    assert budget(service).realized_pnl_usd == D(20)


def test_budget_reserves_only_new_exposure_and_flags_missing_prices(service):
    position = Position(instrument=STOCK, quantity=D(-5), average_cost=D(20), market_price=D(30))
    cover = order("1", Side.BUY, 5, order_type=OrderType.LIMIT, limit_price=D(30))
    short = order(
        "2", Side.SELL, 4, order_type=OrderType.LIMIT, limit_price=D(30), filled_quantity=D(1),
    )
    market = order("3", Side.SELL, 1, order_type=OrderType.MARKET)
    result = budget(service, [position], [cover, short, market])
    assert result.open_position_cost_usd == D(100)
    assert result.open_order_reserve_usd == D(90)
    assert result.unknown_order_value


@pytest.mark.parametrize("link", [{"parent_id": "99"}, {"oca_group": "stop-target"}])
def test_mutually_exclusive_exits_use_the_same_closing_shares(service, link):
    position = Position(instrument=STOCK, quantity=D(5), average_cost=D(20))
    stop = order("1", Side.SELL, 5, order_type=OrderType.STOP, stop_price=D(15), **link)
    target = order("2", Side.SELL, 5, order_type=OrderType.LIMIT, limit_price=D(25), **link)
    result = budget(service, [position], [stop, target])
    assert result.open_order_reserve_usd == 0
    assert not result.unknown_order_value
    oversized_target = target.model_copy(update={"quantity": D(7)})
    result = budget(service, [position], [stop, oversized_target])
    assert result.open_order_reserve_usd == D(50)


def test_partial_parent_reserves_remainder_and_children_do_not_hide_a_separate_order(service):
    position = Position(instrument=STOCK, quantity=D(4), average_cost=D(20))
    parent = order("1", Side.BUY, 10, order_type=OrderType.LIMIT,
                   limit_price=D(20), filled_quantity=D(4))
    stop = order("2", Side.SELL, 10, order_type=OrderType.STOP, stop_price=D(15), parent_id="1")
    target = order("3", Side.SELL, 10, order_type=OrderType.LIMIT, limit_price=D(30), parent_id="1")
    separate = order("4", Side.SELL, 1, order_type=OrderType.LIMIT, limit_price=D(25))
    assert budget(service, [position], [parent, stop, target]).open_order_reserve_usd == D(120)
    assert budget(service, [position], [parent, stop, target, separate]).open_order_reserve_usd == D(145)


def test_unknown_position_cost_and_unvalued_entry_make_budget_incomplete(service):
    position = Position(instrument=STOCK, quantity=D(1), average_cost=D(0))
    derivative = order("1", Side.BUY, 1, order_type=OrderType.LIMIT, limit_price=D(5))
    derivative = derivative.model_copy(update={
        "instrument": STOCK.model_copy(update={"kind": InstrumentKind.OTHER}),
    })
    assert budget(service, [position]).unknown_order_value
    assert budget(service, orders=[derivative]).unknown_order_value


def test_risk_partially_protected_and_daily_loss_in_usd(service):
    position = Position(instrument=STOCK, quantity=D(10), average_cost=D(20), market_price=D(25))
    stop = order("1", Side.SELL, 4, order_type=OrderType.STOP, stop_price=D(20))
    risk = service.risk_view(
        summary=summary(), positions=[position], orders=[stop], budget=budget(service),
    )
    assert risk.positions[0].flagged
    assert risk.total_open_risk_usd == D(170)  # 4 * 5 + 6 * 25
    assert risk.daily_pnl_usd == D(-150)
    assert risk.daily_loss_limit_exceeded


def test_no_stop_counts_full_value_and_missing_fx_is_unknown(service):
    position = Position(instrument=STOCK, quantity=D(2), average_cost=D(10), market_price=D(12))
    risk = service.risk_view(summary=None, positions=[position], orders=[], budget=budget(service))
    assert risk.positions_without_stop == 1
    assert risk.total_open_risk_usd == D(24)
    assert rate_to_usd("USD", summary("1.44774")) == 1
    assert rate_to_usd("EUR", summary()) is None
