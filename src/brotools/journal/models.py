"""Durable trade, approval and journal records."""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from ..broker import Instrument, Order
from ..common.settings import CommissionSettings, RiskSettings, Settings
from ..portfolio.models import StoredExecution
from ..risk.preview import TradePreview

PaperAccountId = Annotated[str, StringConstraints(pattern=r"^D[A-Za-z0-9]{1,31}$")]
ProposalId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
NoteText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ProposalState(StrEnum):
    PROPOSED = "proposed"
    CLAIMED = "claimed"
    UNCERTAIN = "uncertain"
    RECONCILED = "reconciled"


class LegRole(StrEnum):
    ENTRY = "entry"
    STOP = "stop"
    TARGET = "target"


class RiskSnapshot(_Record):
    risk: RiskSettings
    commissions: CommissionSettings
    virtual_budget_start_usd: Decimal
    canadian_block_enabled: bool

    @classmethod
    def from_settings(cls, settings: Settings):
        return cls(
            risk=settings.risk, commissions=settings.commissions,
            virtual_budget_start_usd=Decimal(str(settings.account.virtual_budget_usd)),
            canadian_block_enabled=settings.canada.block_api_orders,
        )


class Approval(_Record):
    claimed_at: AwareDatetime
    review: TradePreview
    risk_settings: RiskSnapshot
    reserved_entry_capital_usd: Decimal


class Leg(_Record):
    role: LegRole
    reference: str
    durable_order_id: str | None = None


class ProposalSummary(_Record):
    proposal_id: ProposalId
    account_id: PaperAccountId
    state: ProposalState
    created_at: AwareDatetime
    instrument: Instrument


class Proposal(_Record):
    proposal_id: ProposalId
    account_id: PaperAccountId
    state: ProposalState
    created_at: AwareDatetime
    review: TradePreview
    risk_settings: RiskSnapshot
    approval: Approval | None = None
    legs: tuple[Leg, ...] = ()
    reservation_active: bool = False
    submission_message: str | None = None

    def summary(self) -> ProposalSummary:
        assert self.review.instrument is not None
        return ProposalSummary(
            proposal_id=self.proposal_id, account_id=self.account_id, state=self.state,
            created_at=self.created_at, instrument=self.review.instrument,
        )


class ClaimResult(_Record):
    won: bool
    proposal: Proposal


class LossLockout(_Record):
    account_id: PaperAccountId
    trading_date: date
    triggered_at: AwareDatetime
    daily_pnl_usd: Decimal
    limit_usd: Decimal


class LossCancellation(_Record):
    durable_order_id: str
    symbol: str
    requested_at: AwareDatetime
    problem: str | None = None


class NoteInput(_Record):
    text: NoteText


class JournalNote(_Record):
    note_id: str
    text: NoteText
    created_at: AwareDatetime


class JournalOverview(_Record):
    account_id: PaperAccountId
    proposals: tuple[ProposalSummary, ...]
    external_orders: tuple[Order, ...]
    external_fills: tuple[StoredExecution, ...]
    daily_loss_lockout: LossLockout | None = None
    reconciled_at: AwareDatetime | None = None
    alerts: tuple[str, ...] = ()


class TradeJournal(_Record):
    proposal: Proposal
    order_events: tuple[Order, ...]
    fills: tuple[StoredExecution, ...]
    notes: tuple[JournalNote, ...]
    commissions_by_currency: dict[str, Decimal] = Field(default_factory=dict)
    known_net_realized_pnl_usd: Decimal | None = None
    pending_commission_count: int = 0
    unconverted_result_count: int = 0
    history_incomplete: bool = False
