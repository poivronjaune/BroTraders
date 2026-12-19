"""M2-T3: real SQLite claims, reconciliation and the shared fill ledger."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from json import dumps
from sqlite3 import connect
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from brotools.broker import (
    AccountSummary, AccountType, Commission, ConnectionState, ConnectionStatus, Execution,
    Instrument, InstrumentKind, Order, OrderError, OrderNotSentError, OrderStatus, OrderType, Side,
)
from brotools.api.runtime import AccountRuntime
from brotools.calendar import Clock
from brotools.calendar.sessions import RegularSession
from brotools.common.settings import AccountSettings, Settings
from brotools.journal.models import LegRole, ProposalState, RiskSnapshot
from brotools.journal.service import overview, trade_details
from brotools.journal.store import JournalConflict, JournalStore
from brotools.portfolio.models import BudgetEntryKind, RiskView
from brotools.portfolio.service import PortfolioService
from brotools.portfolio.store import SCHEMA, PortfolioStore
from brotools.risk.preview import BracketTerms, TradeEstimate, TradePreview, TradePreviewRequest
from brotools.trading.reconciliation import observe_daily_loss
from brotools.trading.orders import approved_bracket, enforce_daily_loss, submit_claim

NOW = datetime(2026, 12, 18, 15, 0, 0, 500_000, tzinfo=UTC)
ACCOUNT = "DU1"
STOCK = Instrument(
    symbol="TEST", currency="USD", kind=InstrumentKind.STOCK, broker_id="1", exchange="NYSE",
)
RISK = RiskSnapshot.from_settings(Settings())
REVIEW = TradePreview(
    as_of=NOW, account_id=ACCOUNT, request=TradePreviewRequest(
        symbol="TEST", broker_id="1", entry_price="50", stop_price="49", target_price="52",
    ),
    instrument=STOCK, maximum_quantity=10,
    terms=BracketTerms(quantity=10, entry_price=D(50), stop_price=D(49), target_price=D(52)),
    estimate=TradeEstimate(
        quantity=10, entry_value_usd=D(500), entry_commission_usd=D(1), stop_commission_usd=D(1),
        target_commission_usd=D(1), loss_at_stop_usd=D(12), net_reward_usd=D(18),
        net_reward_to_risk=D("1.5"), commission_plan="fixed", excludes=(),
    ),
)


@pytest.fixture
def store(tmp_path):
    with PortfolioStore(tmp_path / "portfolio.db") as portfolio:
        yield JournalStore(portfolio)


def claim(store, proposal_id):
    return store.claim(ACCOUNT, proposal_id, REVIEW, RISK, store.account_revision(ACCOUNT))


def bracket_order(proposal, role=LegRole.ENTRY, status=OrderStatus.WORKING, **changes):
    leg = next(leg for leg in proposal.legs if leg.role is role)
    entry = next(leg for leg in proposal.legs if leg.role is LegRole.ENTRY)
    values = dict(
        broker_order_id=leg.reference, reference=leg.reference,
        parent_id=None if role is LegRole.ENTRY else entry.reference,
        durable_order_id=str(list(LegRole).index(role) + 100),
        instrument=STOCK, side=Side.BUY if role is LegRole.ENTRY else Side.SELL,
        quantity=D(10), order_type=OrderType.STOP if role is LegRole.STOP else OrderType.LIMIT,
        status=status, updated_at=NOW,
    )
    return Order(**(values | changes))


def fill(execution_id, **changes):
    values = dict(
        execution_id=execution_id, broker_order_id="100", instrument=STOCK,
        side=Side.BUY, quantity=D(10), price=D(50), time=NOW.replace(microsecond=0),
    )
    return Execution(**(values | changes))


def test_duplicate_claim_returns_same_refs_snapshot_and_reservation(store):
    saved = store.save_proposal(ACCOUNT, REVIEW, RISK)
    first = claim(store, saved.proposal_id)
    second = claim(store, saved.proposal_id)
    assert first.won and not second.won
    assert first.proposal == second.proposal
    assert len({leg.reference for leg in first.proposal.legs}) == 3
    assert first.proposal.approval.reserved_entry_capital_usd == D(501)


def test_pre_trailing_proposal_can_still_be_approved_as_a_fixed_bracket(store):
    proposal = store.save_proposal(ACCOUNT, REVIEW, RISK)
    prior = REVIEW.model_dump(mode="json")
    for fields in (prior["request"], prior["terms"]):
        for key in ("exit_type", "trail_amount", "trail_percent"):
            fields.pop(key, None)
    with store.write():
        store.db.execute(
            "UPDATE trade_proposals SET review = ? WHERE proposal_id = ?",
            (dumps(prior), proposal.proposal_id),
        )
    approved = claim(store, proposal.proposal_id).proposal
    assert len(approved.legs) == 3
    assert approved_bracket(approved).take_profit.limit_price == D(52)


@pytest.mark.parametrize("same_proposal", [True, False])
def test_concurrent_claims_cannot_both_win(store, same_proposal):
    first = store.save_proposal(ACCOUNT, REVIEW, RISK)
    second = first if same_proposal else store.save_proposal(ACCOUNT, REVIEW, RISK)
    barrier = Barrier(2)

    def compete(proposal_id):
        with PortfolioStore(store.portfolio.path) as portfolio:
            competing = JournalStore(portfolio)
            revision = competing.account_revision(ACCOUNT)
            barrier.wait(timeout=5)
            try:
                return competing.claim(ACCOUNT, proposal_id, REVIEW, RISK, revision).won
            except JournalConflict:
                return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(compete, (first.proposal_id, second.proposal_id))) == [False, True]
    assert store.reservation(ACCOUNT) is not None


def test_changed_terms_cannot_be_claimed(store):
    saved = store.save_proposal(ACCOUNT, REVIEW, RISK)
    changed = REVIEW.model_copy(update={"warnings": ("new warning",)})
    with pytest.raises(JournalConflict, match="preview has changed"):
        store.claim(ACCOUNT, saved.proposal_id, changed, RISK, 0)
    assert store.reservation(ACCOUNT) is None


@pytest.mark.parametrize("problem, reserved", [
    (OrderError("interrupted staging"), True),
    (OrderNotSentError("connection changed"), False),
])
def test_failed_submission_is_recorded_and_the_same_claim_is_not_retried(store, problem, reserved):
    proposal = store.save_proposal(ACCOUNT, REVIEW, RISK)
    broker = SimpleNamespace(place_bracket=AsyncMock(side_effect=problem))
    result = asyncio.run(submit_claim(broker, store, claim(store, proposal.proposal_id)))
    replay = asyncio.run(submit_claim(broker, store, claim(store, proposal.proposal_id)))
    broker.place_bracket.assert_awaited_once()
    assert result == replay
    assert result.reservation_active is reserved
    assert str(problem) == result.submission_message


def test_winning_claim_records_exactly_one_bracket_request(store):
    proposal = store.save_proposal(ACCOUNT, REVIEW, RISK)
    first = claim(store, proposal.proposal_id)
    broker = SimpleNamespace(place_bracket=AsyncMock(return_value=[
        bracket_order(first.proposal, role, OrderStatus.PENDING) for role in LegRole
    ]))
    result = asyncio.run(submit_claim(broker, store, first))
    assert result.reservation_active
    request = broker.place_bracket.await_args.args[0]
    assert request.entry.reference == first.proposal.legs[0].reference
    assert request.stop_loss.quantity == proposal.review.terms.quantity
    detail = trade_details(store, ACCOUNT, proposal.proposal_id)
    assert len(detail.order_events) == 3


@pytest.fixture
def paper_runtime(store):
    class FixedClock(Clock):
        def now(self):
            return NOW

        async def sleep_until(self, moment):
            raise NotImplementedError

    settings = Settings(account=AccountSettings(paper_order_verification=True))
    runtime = AccountRuntime(settings, PortfolioService(store.portfolio, settings, FixedClock()))
    runtime.broker._status = ConnectionStatus(
        state=ConnectionState.CONNECTED, account_type=AccountType.PAPER, account_id=ACCOUNT,
    )
    runtime.summary = AccountSummary(
        account_id=ACCOUNT, base_currency="USD", net_liquidation=D(5000), total_cash=D(5000),
        buying_power=D(5000), daily_pnl=D(0), daily_pnl_as_of=NOW, as_of=NOW,
    )
    runtime._snapshot_at = NOW
    runtime._refresh = AsyncMock()
    runtime.preview = AsyncMock(return_value=REVIEW)
    return runtime, settings


def test_runtime_approval_claims_before_the_write_and_serializes_retries(store, paper_runtime):
    runtime, settings = paper_runtime
    proposal = store.save_proposal(ACCOUNT, REVIEW, RISK)

    async def write_bracket(request, *, account_id):
        reserved = store.reservation(account_id)
        assert reserved.approval is not None and reserved.state is ProposalState.CLAIMED
        assert request.entry.reference == reserved.legs[0].reference
        await asyncio.sleep(0)
        return [bracket_order(reserved, role, OrderStatus.PENDING) for role in LegRole]

    runtime.broker.place_bracket = AsyncMock(side_effect=write_bracket)

    async def approve_twice():
        return await asyncio.gather(*(
            runtime.approve(ACCOUNT, proposal.proposal_id, settings) for _ in range(2)
        ))

    first, second = asyncio.run(approve_twice())
    assert first == second
    runtime.broker.place_bracket.assert_awaited_once()


def test_runtime_refuses_to_claim_if_refresh_invalidates_account(store, paper_runtime):
    runtime, settings = paper_runtime
    proposal = store.save_proposal(ACCOUNT, REVIEW, RISK)
    runtime.broker.place_bracket = AsyncMock()

    async def invalidate():
        runtime.stale_reason = "Snapshot lost during refresh"

    runtime._refresh.side_effect = invalidate
    with pytest.raises(JournalConflict, match="Snapshot lost during refresh"):
        asyncio.run(runtime.approve(ACCOUNT, proposal.proposal_id, settings))
    runtime.broker.place_bracket.assert_not_awaited()
    assert store.reservation(ACCOUNT) is None


def test_restart_absence_keeps_reservation_and_matching_open_bracket_reconciles(store):
    proposal = claim(store, store.save_proposal(ACCOUNT, REVIEW, RISK).proposal_id).proposal
    note = store.add_note(ACCOUNT, proposal.proposal_id, "  Check the entry  ", NOW)

    with PortfolioStore(store.portfolio.path) as portfolio:
        restarted = JournalStore(portfolio)
        restarted.reconcile_snapshot(ACCOUNT, [], (), NOW + timedelta(seconds=1))
        assert restarted.reservation(ACCOUNT).state is ProposalState.UNCERTAIN
        assert restarted.notes(ACCOUNT, proposal.proposal_id) == (note,)
        orders = [bracket_order(proposal, role) for role in LegRole]
        restarted.reconcile_snapshot(ACCOUNT, orders[:1], (), NOW + timedelta(seconds=2))
        assert restarted.reservation(ACCOUNT) is not None
        unlinked = orders[1].model_copy(update={"parent_id": None})
        restarted.reconcile_snapshot(ACCOUNT, [orders[0], unlinked, orders[2]], (), NOW + timedelta(seconds=2))
        assert restarted.reservation(ACCOUNT) is not None
        restarted.reconcile_snapshot(ACCOUNT, orders, (), NOW + timedelta(seconds=3))
        assert restarted.reservation(ACCOUNT) is None
        assert restarted.proposal(ACCOUNT, proposal.proposal_id).state is ProposalState.RECONCILED


def test_trailing_claim_has_two_refs_and_waits_for_linked_stop_after_partial_fill(store):
    request = TradePreviewRequest.model_validate({
        **REVIEW.request.model_dump(), "target_price": None, "exit_type": "trailing", "trail_percent": "2",
    })
    review = REVIEW.model_copy(update={
        "request": request,
        "terms": REVIEW.terms.model_copy(update={
            "target_price": None, "target_type": None, "stop_type": "trailing_stop", "trail_percent": D(2),
        }),
        "estimate": REVIEW.estimate.model_copy(update={
            "target_commission_usd": None, "net_reward_usd": None, "net_reward_to_risk": None,
        }),
    })
    proposal = store.save_proposal(ACCOUNT, review, RISK)
    approved = store.claim(ACCOUNT, proposal.proposal_id, review, RISK, 0).proposal
    assert [leg.role for leg in approved.legs] == [LegRole.ENTRY, LegRole.STOP]
    assert approved_bracket(approved).take_profit is None
    assert approved_bracket(approved).stop_loss.trail_percent == D(2)
    entry = bracket_order(approved, filled_quantity=D(4))
    stop = bracket_order(
        approved, LegRole.STOP, order_type=OrderType.TRAILING_STOP,
        status=OrderStatus.INACTIVE, stop_price=D(49), trail_percent=D(2),
    )
    store.portfolio.record_execution(fill("partial-trailing", quantity=D(4), reference=entry.reference), ACCOUNT)
    store.reconcile_snapshot(ACCOUNT, [entry, stop], (), NOW + timedelta(seconds=1))
    assert store.reservation(ACCOUNT).state is ProposalState.UNCERTAIN
    working_stop = stop.model_copy(update={"status": OrderStatus.WORKING, "quantity": D(4), "stop_price": D("49.75")})
    with PortfolioStore(store.portfolio.path) as portfolio:
        restarted = JournalStore(portfolio)
        restarted.reconcile_snapshot(ACCOUNT, [entry, working_stop], (), NOW + timedelta(seconds=2))
        assert restarted.reservation(ACCOUNT) is None
        assert trade_details(restarted, ACCOUNT, proposal.proposal_id).order_events[-1].stop_price == D("49.75")


def test_events_link_on_durable_id_commissions_use_one_ledger_and_corrections_replace(store):
    proposal = claim(store, store.save_proposal(ACCOUNT, REVIEW, RISK).proposal_id).proposal
    entry = bracket_order(proposal)
    store.record_order(ACCOUNT, entry)
    store.record_order(ACCOUNT, entry.model_copy(update={"updated_at": NOW + timedelta(seconds=1)}))
    terminal = entry.model_copy(update={
        "status": OrderStatus.FILLED, "filled_quantity": D(10), "updated_at": NOW + timedelta(seconds=2),
    })
    store.record_order(ACCOUNT, terminal)
    store.record_order(ACCOUNT, entry.model_copy(update={"updated_at": NOW + timedelta(seconds=3)}))

    store.portfolio.record_commission(Commission(
        execution_id="v2", amount=D("1.25"), currency="USD", realized_pnl=D(8),
    ), D(1), NOW, NOW)
    store.portfolio.record_execution(fill(
        "v2", correction_group="fill1", revision=2, durable_order_id="100",
    ), ACCOUNT)
    store.portfolio.record_execution(fill(
        "v1", correction_group="fill1", revision=1, durable_order_id="100",
    ), ACCOUNT)
    store.portfolio.record_execution(fill("elsewhere", durable_order_id="100"), "DU2")
    store.reconcile_snapshot(ACCOUNT, [], (), NOW + timedelta(seconds=4))

    detail = trade_details(store, ACCOUNT, proposal.proposal_id)
    assert [event.status for event in detail.order_events] == [OrderStatus.WORKING, OrderStatus.FILLED]
    assert [row.execution_id for row in detail.fills] == ["v2"]
    assert detail.commissions_by_currency == {"USD": D("1.25")}
    assert detail.known_net_realized_pnl_usd == D(8)
    assert detail.pending_commission_count == 0
    assert not detail.history_incomplete
    assert store.reservation(ACCOUNT) is None
    assert [row.execution_id for row in overview(store, "DU2", NOW.date(), 100, 0).external_fills] == ["elsewhere"]
    assert trade_details(store, "DU2", proposal.proposal_id) is None
    assert store.add_note("DU2", proposal.proposal_id, "wrong account", NOW) is None


def test_execution_reference_without_order_events_and_missing_costs(store):
    proposal = claim(store, store.save_proposal(ACCOUNT, REVIEW, RISK).proposal_id).proposal
    entry = bracket_order(proposal)
    store.portfolio.record_execution(fill("partial", quantity=D(4), reference=entry.reference), ACCOUNT)
    detail = trade_details(store, ACCOUNT, proposal.proposal_id)
    assert detail.pending_commission_count == 1
    assert detail.history_incomplete
    assert not detail.commissions_by_currency
    assert detail.known_net_realized_pnl_usd is None


def test_daily_lockout_survives_recovery_and_restart_but_is_account_and_day_scoped(store):
    session = RegularSession(trading_date=NOW.date(), as_of=NOW)
    risk = RiskView(
        positions=(), total_open_risk_usd=D(0), positions_without_stop=0,
        daily_pnl_usd=D(-150), daily_loss_limit_usd=D(150), daily_loss_limit_used_pct=D(3),
        daily_loss_limit_exceeded=True, as_of=NOW,
    )
    observe_daily_loss(store, ACCOUNT, risk, session)
    observe_daily_loss(store, ACCOUNT, risk.model_copy(update={"daily_loss_limit_exceeded": False}), session)
    with PortfolioStore(store.portfolio.path) as portfolio:
        restarted = JournalStore(portfolio)
        assert restarted.loss_lockout(ACCOUNT, NOW.date()).daily_pnl_usd == D(-150)
        assert restarted.loss_lockout(ACCOUNT, NOW.date() + timedelta(days=1)) is None
        assert restarted.loss_lockout("DU2", NOW.date()) is None
        proposal = restarted.save_proposal(ACCOUNT, REVIEW, RISK)
        with pytest.raises(JournalConflict, match="daily loss limit"):
            claim(restarted, proposal.proposal_id)


def test_loss_cancellation_only_targets_wholly_unfilled_entries_and_is_durable(store):
    from brotools.journal.models import LossLockout

    lockout = LossLockout(
        account_id=ACCOUNT, trading_date=NOW.date(), triggered_at=NOW, daily_pnl_usd=D(-150), limit_usd=D(150),
    )
    store.latch_loss(lockout)
    entry = Order(
        broker_order_id="100", durable_order_id="100", instrument=STOCK, side=Side.BUY,
        quantity=D(10), order_type=OrderType.LIMIT, status=OrderStatus.WORKING, updated_at=NOW,
    )
    child = entry.model_copy(update={
        "broker_order_id": "101", "durable_order_id": "101", "side": Side.SELL, "parent_id": "100",
    })
    partial = entry.model_copy(update={
        "broker_order_id": "102", "durable_order_id": "102", "filled_quantity": D(4),
    })
    broker = SimpleNamespace(cancel_order=AsyncMock())
    result = asyncio.run(enforce_daily_loss(broker, store, lockout, [], [entry, child, partial], NOW))
    broker.cancel_order.assert_awaited_once_with(entry, account_id=ACCOUNT)
    assert any("102" in alert and "protection" in alert for alert in result)
    with PortfolioStore(store.portfolio.path) as portfolio:
        restarted = JournalStore(portfolio)
        result = asyncio.run(enforce_daily_loss(broker, restarted, lockout, [], [], NOW))
        assert any("has not confirmed" in alert for alert in result)
        restarted.record_order(ACCOUNT, entry.model_copy(update={"status": OrderStatus.CANCELLED}))
        assert not asyncio.run(enforce_daily_loss(broker, restarted, lockout, [], [], NOW))
    broker.cancel_order.assert_awaited_once()


def test_migration_keeps_v1_budget_and_fills(tmp_path):
    path = tmp_path / "old.db"
    with connect(path) as db:
        db.executescript(SCHEMA.replace("revision INTEGER NOT NULL,\n    durable_order_id TEXT", "revision INTEGER NOT NULL"))
        db.execute("PRAGMA user_version = 1")
        db.execute(
            "INSERT INTO budget_entries (entry_id, kind, amount_usd, created_at) VALUES (?, 'adjustment', '22', ?)",
            ("old-budget", NOW.isoformat()),
        )
        db.execute(
            "INSERT INTO executions (execution_id, broker_order_id, account_id, symbol, currency,"
            " instrument_kind, side, quantity, price, fill_time, updated_at, revision)"
            " VALUES ('old-fill', '100', 'DU1', 'TEST', 'USD', 'stock', 'buy', '10', '50', ?, ?, 0)",
            (NOW.isoformat(), NOW.isoformat()),
        )
    with PortfolioStore(path) as portfolio:
        journal = JournalStore(portfolio)
        assert portfolio.connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert portfolio.list_entries()[0].kind is BudgetEntryKind.ADJUSTMENT
        assert portfolio.list_entries()[0].amount_usd == D(22)
        row = overview(journal, ACCOUNT, NOW.date(), 100, 0).external_fills[0]
        assert row.execution_id == "old-fill" and row.durable_order_id is None
