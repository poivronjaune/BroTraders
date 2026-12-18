"""Connect to paper TWS and maintain the account view independently of clients."""

import asyncio
import logging
import sqlite3
from contextlib import suppress
from datetime import datetime, timedelta

from ..broker import (
    AccountSummary, BrokerError, BrokerEvent, ConnectionState, ConnectionStatus,
    Execution, Order, Position,
)
from ..broker.ibkr import IbkrBroker
from ..broker.supervisor import ConnectionSupervisor
from ..calendar.sessions import us_regular_session
from ..common.settings import Settings
from ..portfolio.models import AccountView
from ..portfolio.service import PortfolioService
from ..portfolio.store import PortfolioError
from ..risk.preview import TradePreview, TradePreviewRequest, assess_preview
from ..trading.preview import qualify_preview

log = logging.getLogger(__name__)
REFRESH_SECONDS = 5
REQUEST_TIMEOUT = 10
MAX_PREVIEW_SNAPSHOT_AGE = timedelta(seconds=REFRESH_SECONDS + REQUEST_TIMEOUT)


class AccountRuntime:
    """All broker and portfolio work takes place on the server event loop."""

    def __init__(self, settings: Settings, portfolio: PortfolioService):
        self.portfolio = portfolio
        self.broker = IbkrBroker(settings.connection)
        self.supervisor = ConnectionSupervisor(self.broker, settings.connection.retry_seconds)
        self.summary: AccountSummary | None = None
        self.positions: list[Position] = []
        self.orders: list[Order] = []
        self.stale_reason: str | None = None
        self._changed = asyncio.Event()
        self._clients: set[asyncio.Queue] = set()
        self._commands = asyncio.Lock()
        self._generation = 0
        self._snapshot_at: datetime | None = None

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
        return self.portfolio.account_view(
            connection=self.broker.status, summary=self.summary,
            positions=self.positions, orders=self.orders, stale_reason=self.stale_reason,
        )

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
        )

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
            self.stale_reason = event.message
            if event.state is ConnectionState.CONNECTED and not event.message:
                if self.summary and self.summary.account_id != event.account_id:
                    self.summary, self.positions, self.orders = None, [], []
                self.stale_reason = "Waiting for a fresh IBKR account snapshot"
            self._changed.set()
        try:
            self.portfolio.on_broker_event(event)
        except (PortfolioError, sqlite3.Error):
            log.exception("Could not record an IBKR account event; will retry from the snapshot")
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
        generation = self._generation
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                positions = await self.broker.positions()
                orders = await self.broker.open_orders()
                executions = await self.broker.executions()
                summary = await self.broker.account_summary()
            if generation != self._generation:
                return
            self.portfolio.sync(summary=summary, executions=executions)
        except (BrokerError, PortfolioError, sqlite3.Error, TimeoutError) as error:
            if generation == self._generation:
                reason = f"Could not refresh the IBKR account: {error or 'request timed out'}"
                if reason != self.stale_reason:
                    log.warning("%s", reason)
                self.stale_reason = reason
        else:
            self.summary, self.positions, self.orders = summary, positions, orders
            self.stale_reason = None
            self._snapshot_at = self.portfolio.clock.now()
        self.notify()

    async def stop(self, task: asyncio.Task) -> None:
        task.cancel()
        try:
            with suppress(asyncio.CancelledError):
                await task
        finally:
            await self.disconnect()
