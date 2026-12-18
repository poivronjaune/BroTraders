"""Connect to paper TWS and maintain the account view independently of clients."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime, timedelta

from ..broker import (
    AccountSummary, AccountType, BrokerError, BrokerEvent, ConnectionState, ConnectionStatus,
    Execution, Order, Position,
)
from ..broker.ibkr import IbkrBroker
from ..broker.supervisor import ConnectionSupervisor
from ..calendar.sessions import NEW_YORK, us_regular_session
from ..common.settings import Settings, SettingsError
from ..journal.models import Proposal, RiskSnapshot
from ..journal.store import JournalConflict, JournalStore
from ..portfolio.models import AccountView
from ..portfolio.service import PortfolioService
from ..portfolio.store import PortfolioError
from ..risk.paper_orders import fresh_session_pnl, paper_order_gate
from ..risk.preview import TradePreview, TradePreviewRequest, assess_preview
from ..trading.orders import enforce_daily_loss, submit_claim
from ..trading.preview import qualify_preview
from ..trading.reconciliation import observe_daily_loss, protection_alerts

log = logging.getLogger(__name__)
REFRESH_SECONDS = 5
REQUEST_TIMEOUT = 10
MAX_PREVIEW_SNAPSHOT_AGE = timedelta(seconds=REFRESH_SECONDS + REQUEST_TIMEOUT)
COMPLETED_REFRESH_INTERVAL = timedelta(seconds=30)


class AccountRuntime:
    """All broker and portfolio work takes place on the server event loop."""

    def __init__(
        self, settings: Settings, portfolio: PortfolioService,
        read_settings: Callable[[], Settings] | None = None,
    ):
        self.portfolio = portfolio
        self.journal = JournalStore(portfolio.store)
        self._read_settings = read_settings
        self.broker = IbkrBroker(settings.connection, clock=portfolio.clock)
        self.supervisor = ConnectionSupervisor(self.broker, settings.connection.retry_seconds)
        self.summary: AccountSummary | None = None
        self.positions: list[Position] = []
        self.orders: list[Order] = []
        self.stale_reason: str | None = None
        self._changed = asyncio.Event()
        self._clients: set[asyncio.Queue] = set()
        self._commands = asyncio.Lock()
        self._snapshots = asyncio.Lock()
        self._generation = 0
        self._snapshot_at: datetime | None = None
        self._completed_at: datetime | None = None

    async def run(self) -> None:
        unsubscribe = self.broker.subscribe(self._on_event)
        try:
            while True:
                self._changed.clear()
                status = self.broker.status
                if status.state is not ConnectionState.CONNECTED or status.message:
                    await self._changed.wait()
                    continue
                await self._refresh()
                await self._cancel_locked_entries()
                try:
                    await asyncio.wait_for(self._changed.wait(), REFRESH_SECONDS)
                except TimeoutError:
                    pass
        finally:
            unsubscribe()

    async def connect(self) -> None:
        async with self._commands:
            # A manual request wakes a supervisor that is waiting to retry.
            if self.supervisor.running and self.broker.status.state is ConnectionState.DISCONNECTED:
                await self.supervisor.stop()
            self.supervisor.start()
            await asyncio.sleep(0)  # allow the supervisor to begin its attempt

    async def disconnect(self) -> None:
        async with self._commands:
            await self.supervisor.stop()

    def view(self, settings: Settings) -> AccountView:
        self.portfolio.settings = settings
        account = self.portfolio.account_view(
            connection=self.broker.status, summary=self.summary,
            positions=self.positions, orders=self.orders, stale_reason=self.stale_reason,
        )
        if account.account is None:
            return account
        _, protection = self.journal.snapshot(account.account.account_id)
        warnings = account.warnings + self._entry_gates(account.account.account_id)
        if not account.stale:
            warnings += protection
        return account.model_copy(update={"warnings": warnings})

    def _entry_gates(self, account_id: str | None) -> tuple[str, ...]:
        if not account_id:
            return ()
        day = self.portfolio.clock.now().astimezone(NEW_YORK).date()
        reasons = []
        if self.journal.loss_lockout(account_id, day):
            reasons.append("The daily loss limit is locked for this US trading day")
        if self.journal.reservation(account_id):
            reasons.append("An earlier app submission is awaiting broker reconciliation")
        return tuple(reasons)

    async def preview(self, request: TradePreviewRequest, settings: Settings) -> TradePreview:
        qualified = await qualify_preview(self.broker, request)
        account = self.view(settings)
        session = us_regular_session(self.portfolio.clock)
        if not account.stale and (
            self._snapshot_at is None
            or not timedelta(0) <= session.as_of - self._snapshot_at <= MAX_PREVIEW_SNAPSHOT_AGE
        ):
            account = account.model_copy(update={
                "stale": True,
                "stale_reason": "Waiting for a fresh IBKR account snapshot",
            })
        return assess_preview(
            request, settings=settings, account=account, session=session,
            instrument=qualified.instrument, increments=qualified.increments,
            lookup_problem=qualified.problem,
            entry_gate_reasons=self._entry_gates(account.connection.account_id),
        )

    async def propose(self, request: TradePreviewRequest, settings: Settings) -> Proposal:
        connection = self.broker.status
        review = await self.preview(request, settings)
        if review.block_reasons:
            raise JournalConflict("; ".join(review.block_reasons))
        if connection is not self.broker.status or not connection.account_id:
            raise JournalConflict("The paper account changed; review the trade again")
        return self.journal.save_proposal(connection.account_id, review, RiskSnapshot.from_settings(settings))

    async def approve(self, account_id: str, proposal_id: str, settings: Settings) -> Proposal:
        async with self._commands:
            proposal = self.journal.proposal(account_id, proposal_id)
            if proposal is None:
                raise JournalConflict("Trade proposal was not found for this paper account")
            if proposal.approval is not None:
                return proposal
            connection = self.broker.status
            session = us_regular_session(self.portfolio.clock)
            if reason := paper_order_gate(settings, self.view(settings), account_id, session):
                raise JournalConflict(reason)
            if proposal.created_at.astimezone(NEW_YORK).date() != session.trading_date:
                raise JournalConflict("Review a fresh proposal for this US trading day")
            revision = self.journal.account_revision(account_id)
            await self._refresh()
            review = await self.preview(proposal.review.request, settings)
            if self._read_settings is not None:
                try:
                    current = self._read_settings()
                except SettingsError as error:
                    raise JournalConflict("Settings are invalid; fix them before approving") from error
                if current != settings:
                    raise JournalConflict("Settings changed during approval; review the proposal again")
            if self.broker.status is not connection:
                raise JournalConflict("The IBKR connection changed during approval; review the proposal again")
            if reason := paper_order_gate(
                settings, self.view(settings), account_id, us_regular_session(self.portfolio.clock),
            ):
                raise JournalConflict(reason)
            if review.block_reasons:
                raise JournalConflict("; ".join(review.block_reasons))
            claim = self.journal.claim(
                account_id, proposal_id, review, RiskSnapshot.from_settings(settings), revision,
            )
            submitted = await submit_claim(self.broker, self.journal, claim)
            if claim.won:
                self._generation += 1
                self._snapshot_at = None
                self.stale_reason = "Waiting for IBKR to reconcile the paper bracket"
                self._changed.set()
                self.notify()
            return submitted

    async def _cancel_locked_entries(self) -> None:
        async with self._commands:
            status = self.broker.status
            if (
                status.state is not ConnectionState.CONNECTED or status.account_type is not AccountType.PAPER
                or status.message or not status.account_id or self._snapshot_at is None or self.stale_reason
            ):
                return
            now_snapshot = self._snapshot_at
            now = self.portfolio.clock.now()
            if not timedelta(0) <= now - now_snapshot <= MAX_PREVIEW_SNAPSHOT_AGE:
                return
            try:
                lockout = self.journal.loss_lockout(status.account_id, now.astimezone(NEW_YORK).date())
                if lockout is None:
                    return
                settings = self._read_settings() if self._read_settings else self.portfolio.settings
                if settings.account.paper_order_verification:
                    alerts = await enforce_daily_loss(
                        self.broker, self.journal, lockout, self.positions, self.orders, now,
                    )
                else:
                    alerts = ("Paper order verification is disabled; review unfilled entries in TWS",)
                self.journal.update_snapshot_alerts(
                    status.account_id, now_snapshot, (*protection_alerts(self.positions, self.orders), *alerts),
                )
            except (SettingsError, PortfolioError, sqlite3.Error):
                log.exception("Could not enforce or record the daily-loss action")
                self.stale_reason = "Daily-loss enforcement needs review in TWS"
            self.notify()

    def _observe_loss(
        self, summary: AccountSummary, positions: list[Position], orders: list[Order],
    ) -> None:
        if summary.daily_pnl is None or summary.daily_pnl >= 0:
            return
        session = us_regular_session(self.portfolio.clock)
        if session.block_reason or not fresh_session_pnl(summary.daily_pnl_as_of, session):
            return
        if self._read_settings is not None:
            try:
                self.portfolio.settings = self._read_settings()
            except SettingsError:
                pass  # Existing account tracking continues with the last valid settings.
        budget = self.portfolio.budget_view(summary=summary, positions=positions, orders=orders)
        risk = self.portfolio.risk_view(summary=summary, positions=positions, orders=orders, budget=budget)
        if observe_daily_loss(self.journal, summary.account_id, risk, session):
            self._changed.set()

    def subscribe(self, queue: asyncio.Queue) -> None:
        self._clients.add(queue)
        queue.put_nowait(None)

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._clients.discard(queue)

    def notify(self) -> None:
        # Each client only needs the newest complete snapshot.
        for queue in self._clients:
            if not queue.full():
                queue.put_nowait(None)

    def _on_event(self, event: BrokerEvent) -> None:
        if isinstance(event, ConnectionStatus):
            self._generation += 1
            self._snapshot_at = None
            self._completed_at = None
            self.stale_reason = event.message
            if event.state is ConnectionState.CONNECTED and not event.message:
                if self.summary and self.summary.account_id != event.account_id:
                    self.summary, self.positions, self.orders = None, [], []
                self.stale_reason = "Waiting for a fresh IBKR account snapshot"
            self._changed.set()
        try:
            self.portfolio.on_broker_event(event)
            status = self.broker.status
            if status.account_type is AccountType.PAPER and status.account_id and not status.message:
                if isinstance(event, Order):
                    self.journal.record_order(status.account_id, event)
                elif (
                    isinstance(event, AccountSummary) and event.account_id == status.account_id
                ):
                    self._observe_loss(event, self.positions, self.orders)
        except (PortfolioError, sqlite3.Error):
            log.exception("Could not record an IBKR account event; will retry from the snapshot")
            self._generation += 1
            self._snapshot_at = None
            self.stale_reason = "Could not record the IBKR account event"
            self._changed.set()
        if isinstance(event, AccountSummary) and not self.stale_reason:
            self.summary = event
        if isinstance(event, Position) and not self.stale_reason:
            # The periodic snapshot also picks up closed positions, for which
            # the broker sends no nonzero Position model.
            for index, position in enumerate(self.positions):
                if position.instrument == event.instrument:
                    self.positions[index] = event
                    break
        if isinstance(event, (Order, Execution)):
            self._generation += 1
            self._snapshot_at = None
            status = self.broker.status
            if status.state is ConnectionState.CONNECTED and not status.message:
                self.stale_reason = "Waiting for a fresh IBKR snapshot after an order or fill"
            self._changed.set()
        self.notify()

    async def _refresh(self) -> None:
        async with self._snapshots:
            await self._read_snapshot()

    async def _read_snapshot(self) -> None:
        generation = self._generation
        now = self.portfolio.clock.now()
        account_id = self.broker.status.account_id
        completed = None
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                if account_id and (
                    self._completed_at is None or (
                        now - self._completed_at >= COMPLETED_REFRESH_INTERVAL
                        and (self.journal.reservation(account_id)
                             or self.journal.loss_lockout(account_id, now.astimezone(NEW_YORK).date()))
                    )
                ):
                    completed = await self.broker.completed_orders()
                positions = await self.broker.positions()
                orders = await self.broker.open_orders()
                executions = await self.broker.executions()
                summary = await self.broker.account_summary()
            if generation != self._generation:
                return
            status = self.broker.status
            if status.account_type is not AccountType.PAPER or status.account_id != summary.account_id:
                raise BrokerError("IBKR snapshot did not match the connected paper account")
            self.portfolio.sync(summary=summary, executions=executions)
            self._observe_loss(summary, positions, orders)
            observed_at = self.portfolio.clock.now()
            self.journal.reconcile_snapshot(
                summary.account_id, orders, protection_alerts(positions, orders), observed_at,
                completed=completed,
            )
        except (BrokerError, PortfolioError, sqlite3.Error, TimeoutError) as error:
            if generation == self._generation:
                reason = f"Could not refresh the IBKR account: {error or 'request timed out'}"
                if reason != self.stale_reason:
                    log.warning("%s", reason)
                self.stale_reason = reason
        else:
            self.summary, self.positions, self.orders = summary, positions, orders
            self.stale_reason = None
            self._snapshot_at = observed_at
            if completed is not None:
                self._completed_at = observed_at
        self.notify()

    async def stop(self, task: asyncio.Task) -> None:
        task.cancel()
        try:
            with suppress(asyncio.CancelledError):
                await task
        finally:
            await self.disconnect()
