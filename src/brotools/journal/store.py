"""SQLite proposal and journal storage, sharing the portfolio's fill ledger."""

from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from json import dumps, loads
from sqlite3 import Row
from uuid import uuid4

from pydantic import TypeAdapter

from ..broker import Order, OrderStatus, OrderType, Side
from ..calendar.sessions import NEW_YORK
from ..portfolio.models import StoredExecution
from ..portfolio.store import PortfolioStore
from ..risk.preview import TradePreview
from .models import (
    Approval, ClaimResult, JournalNote, Leg, LegRole, LossCancellation, LossLockout, NoteText, PaperAccountId,
    Proposal, ProposalState, RiskSnapshot,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS journal_accounts (
    account_id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL DEFAULT 0,
    reconciled_at TEXT,
    alerts TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS trade_proposals (
    proposal_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES journal_accounts(account_id),
    created_at TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('proposed', 'claimed', 'uncertain', 'reconciled')),
    review TEXT NOT NULL,
    risk_settings TEXT NOT NULL,
    approval TEXT,
    submission_message TEXT,
    reservation_active INTEGER NOT NULL DEFAULT 0 CHECK (reservation_active IN (0, 1))
);
CREATE INDEX IF NOT EXISTS journal_proposals_by_account ON trade_proposals(account_id, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS journal_one_active_reservation ON trade_proposals(account_id)
    WHERE reservation_active = 1;
CREATE TABLE IF NOT EXISTS trade_legs (
    reference TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL REFERENCES trade_proposals(proposal_id),
    account_id TEXT NOT NULL REFERENCES journal_accounts(account_id),
    role TEXT NOT NULL CHECK (role IN ('entry', 'stop', 'target')),
    durable_order_id TEXT,
    UNIQUE (proposal_id, role),
    UNIQUE (account_id, durable_order_id)
);
CREATE TABLE IF NOT EXISTS journal_order_events (
    event_id INTEGER PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES journal_accounts(account_id),
    identity TEXT NOT NULL,
    event_time TEXT NOT NULL,
    payload TEXT NOT NULL,
    UNIQUE (account_id, identity, event_time, payload)
);
CREATE INDEX IF NOT EXISTS journal_order_history
    ON journal_order_events(account_id, identity, event_time);
CREATE TABLE IF NOT EXISTS trade_notes (
    note_id TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL REFERENCES trade_proposals(proposal_id),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_loss_lockouts (
    account_id TEXT NOT NULL REFERENCES journal_accounts(account_id),
    trading_date TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (account_id, trading_date)
);
CREATE TABLE IF NOT EXISTS loss_cancellations (
    account_id TEXT NOT NULL REFERENCES journal_accounts(account_id),
    trading_date TEXT NOT NULL,
    durable_order_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    requested_at TEXT NOT NULL,
    problem TEXT,
    PRIMARY KEY (account_id, trading_date, durable_order_id)
);
"""

_ACCOUNT_ID = TypeAdapter(PaperAccountId)
_NOTE_TEXT = TypeAdapter(NoteText)
_ALERTS = TypeAdapter(tuple[str, ...])


class JournalConflict(Exception):
    """A proposal can no longer be claimed under the reviewed terms."""


def _stamp(moment: datetime) -> str:
    if moment.utcoffset() is None:
        raise ValueError("Journal times require a time zone")
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


class JournalStore:
    def __init__(self, portfolio: PortfolioStore):
        self.portfolio = portfolio
        self._connection = None

    @property
    def db(self):
        database = self.portfolio.connection
        if database is not self._connection:
            with database:
                database.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
                columns = {row["name"] for row in database.execute("PRAGMA table_info(trade_proposals)")}
                if "submission_message" not in columns:
                    database.execute("ALTER TABLE trade_proposals ADD COLUMN submission_message TEXT")
            self._connection = database
        return database

    @contextmanager
    def write(self):
        database = self.db
        with database:
            database.execute("BEGIN IMMEDIATE")
            yield

    def _ensure_account(self, account_id: str) -> None:
        _ACCOUNT_ID.validate_python(account_id)
        self.db.execute("INSERT OR IGNORE INTO journal_accounts (account_id) VALUES (?)", (account_id,))

    def account_revision(self, account_id: str) -> int:
        row = self.db.execute(
            "SELECT revision FROM journal_accounts WHERE account_id = ?", (account_id,),
        ).fetchone()
        return row["revision"] if row else 0

    def _advance_revision(self, account_id: str) -> None:
        self.db.execute("UPDATE journal_accounts SET revision = revision + 1 WHERE account_id = ?", (account_id,))

    def save_proposal(self, account_id: str, review: TradePreview, risk: RiskSnapshot) -> Proposal:
        if (
            review.account_id != account_id or review.terms is None or review.instrument is None
            or review.estimate is None or review.block_reasons
        ):
            raise JournalConflict("Only an eligible server preview can be saved as a proposal")
        proposal_id = uuid4().hex
        with self.write():
            self._ensure_account(account_id)
            self.db.execute(
                "INSERT INTO trade_proposals (proposal_id, account_id, created_at, state, review, risk_settings)"
                " VALUES (?, ?, ?, 'proposed', ?, ?)",
                (proposal_id, account_id, _stamp(review.as_of), review.model_dump_json(), risk.model_dump_json()),
            )
        saved = self.proposal(account_id, proposal_id)
        assert saved is not None
        return saved

    def proposal(self, account_id: str, proposal_id: str) -> Proposal | None:
        row = self.db.execute(
            "SELECT * FROM trade_proposals WHERE account_id = ? AND proposal_id = ?",
            (account_id, proposal_id),
        ).fetchone()
        return self._proposal(row) if row else None

    def _proposal(self, row: Row) -> Proposal:
        legs = self.db.execute(
            "SELECT role, reference, durable_order_id FROM trade_legs WHERE proposal_id = ? ORDER BY rowid",
            (row["proposal_id"],),
        )
        return Proposal(
            proposal_id=row["proposal_id"], account_id=row["account_id"], state=row["state"],
            created_at=row["created_at"], review=TradePreview.model_validate_json(row["review"]),
            risk_settings=RiskSnapshot.model_validate_json(row["risk_settings"]),
            approval=Approval.model_validate_json(row["approval"]) if row["approval"] else None,
            legs=tuple(Leg(**dict(leg)) for leg in legs), reservation_active=bool(row["reservation_active"]),
            submission_message=row["submission_message"],
        )

    def proposals(self, account_id: str, limit: int, offset: int) -> list[Proposal]:
        rows = self.db.execute(
            "SELECT * FROM trade_proposals WHERE account_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
            (account_id, limit, offset),
        )
        return [self._proposal(row) for row in rows]

    def reservation(self, account_id: str) -> Proposal | None:
        row = self.db.execute(
            "SELECT * FROM trade_proposals WHERE account_id = ? AND reservation_active = 1", (account_id,),
        ).fetchone()
        return self._proposal(row) if row else None

    def claim(
        self, account_id: str, proposal_id: str, review: TradePreview,
        risk: RiskSnapshot, expected_revision: int,
    ) -> ClaimResult:
        """Atomically acquire the only unconfirmed reservation for this account.

        The caller reads the revision before rechecking the account and request.
        It may initiate submission only when this call returns won=True.
        """
        with self.write():
            saved = self.proposal(account_id, proposal_id)
            if saved is None:
                raise JournalConflict("Proposal was not found for this paper account")
            if saved.approval is not None:
                return ClaimResult(won=False, proposal=saved)
            if (
                review.account_id != account_id or review.block_reasons
                or review.terms is None or review.estimate is None
                or review.as_of < saved.created_at
                or review.request != saved.review.request or review.instrument != saved.review.instrument
                or review.terms != saved.review.terms or review.warnings != saved.review.warnings
                or review.estimate != saved.review.estimate
            ):
                raise JournalConflict("The approved preview has changed; review a fresh proposal")
            if self.account_revision(account_id) != expected_revision or self.reservation(account_id):
                raise JournalConflict("Account submission state changed; review the account again")
            if self.loss_lockout(account_id, review.as_of.astimezone(NEW_YORK).date()):
                raise JournalConflict("The daily loss limit is locked for this US trading day")
            approval = Approval(
                claimed_at=review.as_of, review=review, risk_settings=risk,
                reserved_entry_capital_usd=review.estimate.entry_capital_usd,
            )
            self.db.execute(
                "UPDATE trade_proposals SET state = 'claimed', approval = ?, reservation_active = 1"
                " WHERE proposal_id = ?",
                (approval.model_dump_json(), proposal_id),
            )
            roles = (LegRole.ENTRY, LegRole.STOP)
            if review.terms.target_price is not None:
                roles += (LegRole.TARGET,)
            self.db.executemany(
                "INSERT INTO trade_legs (reference, proposal_id, account_id, role) VALUES (?, ?, ?, ?)",
                [(uuid4().hex, proposal_id, account_id, role.value) for role in roles],
            )
            self._advance_revision(account_id)
            claimed = self.proposal(account_id, proposal_id)
            assert claimed is not None
            return ClaimResult(won=True, proposal=claimed)

    def loss_lockout(self, account_id: str, trading_date: date) -> LossLockout | None:
        row = self.db.execute(
            "SELECT payload FROM daily_loss_lockouts WHERE account_id = ? AND trading_date = ?",
            (account_id, trading_date.isoformat()),
        ).fetchone()
        return LossLockout.model_validate_json(row["payload"]) if row else None

    def latch_loss(self, lockout: LossLockout) -> bool:
        with self.write():
            self._ensure_account(lockout.account_id)
            result = self.db.execute(
                "INSERT OR IGNORE INTO daily_loss_lockouts (account_id, trading_date, payload) VALUES (?, ?, ?)",
                (lockout.account_id, lockout.trading_date.isoformat(), lockout.model_dump_json()),
            )
            return bool(result.rowcount)

    def mark_submission_problem(
        self, account_id: str, proposal_id: str, message: str, *, definitely_not_sent: bool,
    ) -> None:
        with self.write():
            result = self.db.execute(
                "UPDATE trade_proposals SET state = ?, reservation_active = ?, submission_message = ?"
                " WHERE account_id = ? AND proposal_id = ? AND reservation_active = 1",
                (ProposalState.RECONCILED if definitely_not_sent else ProposalState.UNCERTAIN,
                 int(not definitely_not_sent), message, account_id, proposal_id),
            )
            if result.rowcount:
                self._advance_revision(account_id)

    def reserve_loss_cancel(
        self, lockout: LossLockout, order: Order, requested_at: datetime,
    ) -> bool:
        assert order.durable_order_id is not None
        with self.write():
            result = self.db.execute(
                "INSERT OR IGNORE INTO loss_cancellations"
                " (account_id, trading_date, durable_order_id, symbol, requested_at) VALUES (?, ?, ?, ?, ?)",
                (lockout.account_id, lockout.trading_date.isoformat(), order.durable_order_id,
                 order.instrument.symbol, _stamp(requested_at)),
            )
            return bool(result.rowcount)

    def mark_cancel_problem(self, lockout: LossLockout, order: Order, problem: str) -> None:
        with self.write():
            self.db.execute(
                "UPDATE loss_cancellations SET problem = ?"
                " WHERE account_id = ? AND trading_date = ? AND durable_order_id = ?",
                (problem, lockout.account_id, lockout.trading_date.isoformat(), order.durable_order_id),
            )

    def loss_cancellations(self, lockout: LossLockout) -> list[LossCancellation]:
        return [LossCancellation(**dict(row)) for row in self.db.execute(
            "SELECT durable_order_id, symbol, requested_at, problem FROM loss_cancellations"
            " WHERE account_id = ? AND trading_date = ? ORDER BY requested_at, durable_order_id",
            (lockout.account_id, lockout.trading_date.isoformat()),
        )]

    def _match_leg(self, account_id: str, activity: Order | StoredExecution) -> Row | None:
        matches = self.db.execute(
            "SELECT trade_legs.*, trade_proposals.review, trade_proposals.approval FROM trade_legs"
            " JOIN trade_proposals USING (proposal_id) WHERE trade_legs.account_id = ?"
            " AND (reference = ? OR durable_order_id = ?)",
            (account_id, activity.reference, activity.durable_order_id),
        ).fetchall()
        if len(matches) != 1:
            return None
        leg = matches[0]
        instrument = TradePreview.model_validate_json(leg["review"]).instrument
        assert instrument is not None
        side = Side.BUY if leg["role"] == LegRole.ENTRY else Side.SELL
        if instrument.broker_id != activity.instrument.broker_id or side is not activity.side:
            return None
        if (
            leg["durable_order_id"] and activity.durable_order_id
            and leg["durable_order_id"] != activity.durable_order_id
        ):
            return None
        if isinstance(activity, StoredExecution):
            claimed_at = Approval.model_validate_json(leg["approval"]).claimed_at
            if activity.account_id != account_id or activity.time < claimed_at.replace(microsecond=0):
                return None
        return leg

    def _bind_leg(self, account_id: str, activity: Order | StoredExecution) -> Row | None:
        leg = self._match_leg(account_id, activity)
        if leg and leg["durable_order_id"] is None and activity.durable_order_id:
            self.db.execute(
                "UPDATE trade_legs SET durable_order_id = ? WHERE reference = ?",
                (activity.durable_order_id, leg["reference"]),
            )
        return leg

    def record_order(self, account_id: str, order: Order) -> None:
        with self.write():
            self._ensure_account(account_id)
            self._record_order(account_id, order)

    def _record_order(self, account_id: str, order: Order) -> Row | None:
        leg = self._bind_leg(account_id, order)
        if leg:
            identity = "ref:" + leg["reference"]
        elif order.durable_order_id:
            identity = "id:" + order.durable_order_id
        else:
            # TWS order IDs without a permanent ID can be reused after reconnect.
            return None
        payload = order.model_dump_json(exclude={"updated_at"})
        event_time = _stamp(order.updated_at)
        latest = self.db.execute(
            "SELECT event_time, payload FROM journal_order_events WHERE account_id = ? AND identity = ?"
            " ORDER BY event_time DESC, event_id DESC LIMIT 1", (account_id, identity),
        ).fetchone()
        if latest:
            previous = self._order(latest)
            if latest["payload"] == payload or (
                previous.status.is_done and not order.status.is_done and event_time >= latest["event_time"]
            ):
                return leg
        self.db.execute(
            "INSERT OR IGNORE INTO journal_order_events (account_id, identity, event_time, payload) VALUES (?, ?, ?, ?)",
            (account_id, identity, event_time, payload),
        )
        return leg

    @staticmethod
    def _order(row: Row) -> Order:
        data = loads(row["payload"])
        # JSON validation restores Decimal values and enums used by the strict broker models.
        data["updated_at"] = row["event_time"]
        return Order.model_validate_json(dumps(data))

    def order_events(self, account_id: str) -> list[Order]:
        return [self._order(row) for row in self.db.execute(
            "SELECT payload, event_time FROM journal_order_events WHERE account_id = ?"
            " ORDER BY event_time, event_id", (account_id,),
        )]

    def activity_proposal_id(self, account_id: str, activity: Order | StoredExecution) -> str | None:
        leg = self._match_leg(account_id, activity)
        return leg["proposal_id"] if leg else None

    def add_note(self, account_id: str, proposal_id: str, text: str, now: datetime) -> JournalNote | None:
        note = JournalNote(note_id=uuid4().hex, text=_NOTE_TEXT.validate_python(text), created_at=now)
        with self.write():
            result = self.db.execute(
                "INSERT INTO trade_notes (note_id, proposal_id, text, created_at)"
                " SELECT ?, proposal_id, ?, ? FROM trade_proposals WHERE account_id = ? AND proposal_id = ?",
                (note.note_id, note.text, _stamp(now), account_id, proposal_id),
            )
        return note if result.rowcount else None

    def notes(self, account_id: str, proposal_id: str) -> tuple[JournalNote, ...]:
        return tuple(JournalNote(**dict(row)) for row in self.db.execute(
            "SELECT note_id, text, trade_notes.created_at FROM trade_notes JOIN trade_proposals USING (proposal_id)"
            " WHERE account_id = ? AND proposal_id = ? ORDER BY trade_notes.created_at, trade_notes.rowid",
            (account_id, proposal_id),
        ))

    def snapshot(self, account_id: str) -> tuple[datetime | None, tuple[str, ...]]:
        row = self.db.execute(
            "SELECT reconciled_at, alerts FROM journal_accounts WHERE account_id = ?", (account_id,),
        ).fetchone()
        if row is None or row["reconciled_at"] is None:
            return None, ()
        return datetime.fromisoformat(row["reconciled_at"]), _ALERTS.validate_json(row["alerts"])

    def reconcile_snapshot(
        self, account_id: str, orders: list[Order], alerts: tuple[str, ...], observed_at: datetime,
        *, completed: list[Order] | None = None,
    ) -> None:
        """Reconcile against a complete snapshot. Absence never proves cancellation."""
        with self.write():
            self._ensure_account(account_id)
            previous_at, _ = self.snapshot(account_id)
            if previous_at is not None and observed_at < previous_at:
                return
            for order in completed or ():
                self._record_order(account_id, order)
            reservation = self.reservation(account_id)
            seen: dict[LegRole, Order] = {}
            for order in orders:
                leg = self._record_order(account_id, order)
                if reservation and leg and leg["proposal_id"] == reservation.proposal_id:
                    seen[LegRole(leg["role"])] = order
            if reservation is not None:
                self._reconcile_reservation(reservation, seen)
            self.db.execute(
                "UPDATE journal_accounts SET reconciled_at = ?, alerts = ? WHERE account_id = ?",
                (_stamp(observed_at), _ALERTS.dump_json(alerts).decode(), account_id),
            )

    def update_snapshot_alerts(
        self, account_id: str, observed_at: datetime, alerts: tuple[str, ...],
    ) -> None:
        with self.write():
            self.db.execute(
                "UPDATE journal_accounts SET alerts = ? WHERE account_id = ? AND reconciled_at = ?",
                (_ALERTS.dump_json(alerts).decode(), account_id, _stamp(observed_at)),
            )

    def _reconcile_reservation(self, proposal: Proposal, seen: dict[LegRole, Order]) -> None:
        approval = proposal.approval
        assert approval is not None and approval.review.terms is not None
        entry = next(leg for leg in proposal.legs if leg.role is LegRole.ENTRY)
        # IBKR may report execution times only to the second.
        after = approval.claimed_at.replace(microsecond=0) - timedelta(microseconds=1)
        filled = Decimal(0)
        stopped = Decimal(0)
        for fill in self.portfolio.list_executions(after, account_id=proposal.account_id):
            leg = self._bind_leg(proposal.account_id, fill)
            if leg and leg["proposal_id"] == proposal.proposal_id:
                if leg["reference"] == entry.reference:
                    filled += fill.quantity
                elif leg["role"] == LegRole.STOP:
                    stopped += fill.quantity
        # Require all approved protection before handing a working entry off to open orders.
        parent = seen.get(LegRole.ENTRY)
        stop = seen.get(LegRole.STOP)
        target = seen.get(LegRole.TARGET)
        terms = approval.review.terms
        stop_confirmed = (
            stop is not None and stop.order_type is OrderType(terms.stop_type) and not stop.status.is_done
            and stop.status is not OrderStatus.PENDING_CANCEL
            and stop.trail_amount == terms.trail_amount and stop.trail_percent == terms.trail_percent
        )
        remaining = filled - stopped
        trailing_covered = (
            remaining == 0 or stop_confirmed and stop.status is OrderStatus.WORKING
            and stop.stop_price is not None and stop.filled_quantity_known
            and stop.quantity - stop.filled_quantity == remaining
        )
        target_confirmed = terms.target_price is None or (
            parent is not None and target is not None and target.order_type is OrderType.LIMIT
            and not target.status.is_done and target.parent_id == parent.broker_order_id
        )
        bracket_working = (
            parent is not None and parent.status in (OrderStatus.WORKING, OrderStatus.PENDING_CANCEL)
            and parent.order_type is OrderType.LIMIT
            and stop_confirmed
            and stop.parent_id == parent.broker_order_id and target_confirmed
            and filled >= parent.filled_quantity
            and (not filled or stop.status is OrderStatus.WORKING)
            and (terms.stop_type != "trailing_stop" or parent.filled_quantity_known)
        )
        terminal = next((
            order for order in reversed(self.order_events(proposal.account_id))
            if order.status.is_done and (leg := self._match_leg(proposal.account_id, order))
            and leg["reference"] == entry.reference
        ), None)
        quantity = terms.quantity
        terminal_accounted = parent is None and terminal is not None and (
            terminal.filled_quantity_known or terminal.status in (OrderStatus.FILLED, OrderStatus.REJECTED)
        ) and filled >= (
            max(terminal.filled_quantity, quantity) if terminal.status is OrderStatus.FILLED
            else terminal.filled_quantity
        )
        confirmed = bracket_working or filled >= quantity or terminal_accounted
        if terms.stop_type == "trailing_stop":
            confirmed = confirmed and trailing_covered
        state = ProposalState.RECONCILED if confirmed else ProposalState.UNCERTAIN
        if proposal.state is not state:
            self.db.execute(
                "UPDATE trade_proposals SET state = ?, reservation_active = ? WHERE proposal_id = ?",
                (state.value, int(not confirmed), proposal.proposal_id),
            )
            # Invalidate reviews taken across any change to account reservations.
            self._advance_revision(proposal.account_id)
