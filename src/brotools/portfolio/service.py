"""Portfolio service: fills, budget and the account view (M1-T3).

The service is the only module the API needs to talk to. It owns no broker
connection: callers pass snapshots or forward broker events to it.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ..broker.models import (
    AccountSummary,
    Commission,
    ConnectionState,
    ConnectionStatus,
    Execution,
    Order,
    Position,
)
from ..calendar import Clock, RealClock
from ..common.settings import PROJECT_ROOT, Settings
from . import fx, ledger, risk
from .models import (
    AccountView,
    BudgetEntry,
    BudgetEntryKind,
    BudgetView,
    RiskView,
)
from .store import PortfolioStore


class PortfolioService:
    def __init__(
        self,
        store: PortfolioStore,
        settings: Settings,
        clock: Clock | None = None,
    ):
        self.store = store
        self.settings = settings
        self.clock = clock or RealClock()
        self._summary: AccountSummary | None = None
        self._account_id = ""

    @classmethod
    def from_settings(
        cls, settings: Settings, clock: Clock | None = None
    ) -> PortfolioService:
        path = PROJECT_ROOT / "DATA" / "portfolio.db"
        return cls(PortfolioStore(path), settings, clock)

    def open(self) -> None:
        self.store.open()

    def close(self) -> None:
        self.store.close()

    def _now(self) -> datetime:
        return self.clock.now()

    def _rates(self, summary: AccountSummary | None) -> dict[str, Decimal]:
        if summary is None:
            return {"USD": Decimal(1)}
        rates = {
            code: rate
            for code in {summary.base_currency, "USD"}
            | {balance.currency for balance in summary.balances}
            if (rate := fx.rate_to_usd(code, summary)) is not None
        }
        return rates

    # Commands

    def reset(self, note: str = "") -> BudgetEntry:
        """Start again from the amount in the settings."""
        amount = Decimal(str(self.settings.account.virtual_budget_usd))
        return self.store.add_entry(
            BudgetEntryKind.RESET, amount, note, self._now()
        )

    def adjust(self, amount_usd: Decimal, note: str = "") -> BudgetEntry:
        return self.store.add_entry(
            BudgetEntryKind.ADJUSTMENT,
            Decimal(str(amount_usd)),
            note,
            self._now(),
        )

    # Ingestion

    def sync(
        self,
        *,
        summary: AccountSummary | None,
        executions: list[Execution],
    ) -> None:
        """Record a broker snapshot. Repeating it never counts a fill twice."""
        if summary is not None:
            self._summary = summary
            self._account_id = summary.account_id
        for execution in executions:
            self.on_broker_event(execution)
        if summary is not None:
            self.store.fill_missing_fx(self._rates(summary), summary.as_of)

    def on_broker_event(self, event: object) -> None:
        """Record a live fill or commission; ignore other broker events."""
        if isinstance(event, AccountSummary):
            self._summary = event
            self._account_id = event.account_id
            self.store.fill_missing_fx(self._rates(event), event.as_of)
        elif isinstance(event, ConnectionStatus) and event.account_id:
            if event.account_id != self._account_id:
                self._summary = None
            self._account_id = event.account_id
        elif isinstance(event, Execution):
            report = event.commission
            rate = self._rates(self._summary).get(report.currency) if report else None
            self.store.record_execution(
                event,
                self._account_id,
                rate,
                (self._summary.as_of if self._summary else self._now())
                if rate is not None else None,
                self._now(),
            )
        elif isinstance(event, Commission):
            rate = self._rates(self._summary).get(event.currency)
            self.store.record_commission(
                event,
                rate,
                (self._summary.as_of if self._summary else self._now())
                if rate is not None else None,
                self._now(),
            )

    # Views

    def budget_view(
        self,
        *,
        summary: AccountSummary | None,
        positions: list[Position],
        orders: list[Order],
    ) -> BudgetView:
        reset, adjustments, executions = self.store.budget_records()
        return ledger.budget_view(
            default_start_usd=Decimal(
                str(self.settings.account.virtual_budget_usd)
            ),
            reset=reset,
            adjustments=adjustments,
            executions=executions,
            positions=positions,
            orders=orders,
            rates=self._rates(summary).get,
            now=self._now(),
        )

    def risk_view(
        self,
        *,
        summary: AccountSummary | None,
        positions: list[Position],
        orders: list[Order],
        budget: BudgetView,
    ) -> RiskView:
        return risk.risk_view(
            positions=positions,
            orders=orders,
            summary=summary,
            budget_usd=budget.budget_usd,
            daily_loss_limit_pct=Decimal(
                str(self.settings.risk.daily_loss_limit_pct)
            ),
            rates=self._rates(summary).get,
            now=self._now(),
        )

    def account_view(
        self,
        *,
        connection: ConnectionStatus,
        summary: AccountSummary | None,
        positions: list[Position],
        orders: list[Order],
        stale_reason: str | None = None,
    ) -> AccountView:
        budget = self.budget_view(
            summary=summary, positions=positions, orders=orders
        )
        risks = self.risk_view(
            summary=summary, positions=positions, orders=orders, budget=budget
        )
        warnings: list[str] = []
        if budget.negative_available:
            warnings.append("Available budget is negative")
        if budget.unknown_order_value:
            warnings.append(
                "Used budget is incomplete: a position or entry order lacks a price or exchange rate"
            )
        if budget.unconverted_realized_count:
            warnings.append(
                f"{budget.unconverted_realized_count} result(s) await an exchange rate"
            )
        if risks.positions_without_stop:
            warnings.append(
                f"{risks.positions_without_stop} position(s) have no working stop"
            )
        if any(row.risk_usd is None for row in risks.positions):
            warnings.append("Total open risk excludes positions with unavailable prices or rates")
        if risks.daily_loss_limit_exceeded:
            warnings.append("Today's loss has passed the daily limit (information only)")
        if summary is not None and risks.daily_pnl_usd is None:
            warnings.append("Daily loss status is unavailable: waiting for IBKR P&L or an exchange rate")

        if stale_reason is None:
            if connection.state is not ConnectionState.CONNECTED:
                stale_reason = connection.message or "Not connected to IBKR"
            elif connection.message or summary is None:
                stale_reason = connection.message or "Waiting for IBKR account data"
        return AccountView(
            as_of=self._now(),
            broker_updated_at=summary.as_of if summary else None,
            stale=stale_reason is not None,
            stale_reason=stale_reason,
            connection=connection,
            account=summary,
            positions=tuple(positions),
            orders=tuple(orders),
            budget=budget,
            risk=risks,
            warnings=tuple(warnings),
        )
