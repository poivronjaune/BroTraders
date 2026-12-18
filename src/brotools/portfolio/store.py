"""SQLite storage for fills and budget entries (M1-T3).

The database lives in the local, Git-ignored data folder. All amounts are
stored as text so that ``Decimal`` never passes through a binary float. Fill
identifiers are primary keys: the same fill cannot be counted twice, including
when commission arrives after the fill.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from ..broker.models import (
    Commission,
    Execution,
    Instrument,
    InstrumentKind,
    Side,
)
from .models import BudgetEntry, BudgetEntryKind, StoredExecution

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS budget_entries (
    entry_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('reset', 'adjustment')),
    amount_usd TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_budget_entries_created_at
    ON budget_entries(created_at);

CREATE TABLE IF NOT EXISTS executions (
    execution_id TEXT PRIMARY KEY,
    broker_order_id TEXT NOT NULL,
    reference TEXT,
    account_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    currency TEXT NOT NULL,
    instrument_kind TEXT NOT NULL,
    exchange TEXT,
    broker_instrument_id TEXT,
    side TEXT NOT NULL,
    quantity TEXT NOT NULL,
    price TEXT NOT NULL,
    fill_time TEXT NOT NULL,
    commission_amount TEXT,
    commission_currency TEXT,
    realized_pnl TEXT,
    realized_pnl_usd TEXT,
    fx_rate_to_usd TEXT,
    fx_time TEXT,
    raw_status TEXT NOT NULL DEFAULT 'fill_only'
        CHECK (raw_status IN ('fill_only', 'complete')),
    updated_at TEXT NOT NULL,
    correction_group TEXT,
    revision INTEGER NOT NULL,
    durable_order_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_executions_fill_time ON executions(fill_time);
CREATE INDEX IF NOT EXISTS idx_executions_account_time
    ON executions(account_id, fill_time);
CREATE INDEX IF NOT EXISTS idx_executions_revision
    ON executions(correction_group, revision);

CREATE TABLE IF NOT EXISTS pending_commissions (
    execution_id TEXT PRIMARY KEY,
    amount TEXT NOT NULL,
    currency TEXT NOT NULL,
    realized_pnl TEXT,
    fx_rate_to_usd TEXT,
    fx_time TEXT,
    seen_at TEXT NOT NULL
);
"""


class PortfolioError(Exception):
    """The local portfolio database could not be used."""


def _iso(value: datetime) -> str:
    if value.utcoffset() is None:
        raise ValueError("the time needs a time zone")
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _decimal(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


class PortfolioStore:
    def __init__(self, path: Path):
        self.path = path
        self._connection: sqlite3.Connection | None = None

    def open(self) -> None:
        if self._connection is not None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path)
        except (OSError, sqlite3.Error) as error:
            raise PortfolioError(f"Cannot open {self.path}: {error}") from error
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if version < SCHEMA_VERSION:
                    columns = {
                        row["name"] for row in connection.execute("PRAGMA table_info(executions)")
                    }
                    if "durable_order_id" not in columns:
                        connection.execute("ALTER TABLE executions ADD COLUMN durable_order_id TEXT")
                    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        except sqlite3.Error as error:
            connection.close()
            raise PortfolioError(f"Cannot open {self.path}: {error}") from error
        self._connection = connection

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def __enter__(self) -> PortfolioStore:
        self.open()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _db(self) -> sqlite3.Connection:
        if self._connection is None:
            self.open()
        assert self._connection is not None
        return self._connection

    @property
    def connection(self) -> sqlite3.Connection:
        """Shared connection for journal tables and the canonical execution ledger."""
        return self._db()

    # Budget entries

    def add_entry(
        self,
        kind: BudgetEntryKind,
        amount_usd: Decimal,
        note: str = "",
        created_at: datetime | None = None,
    ) -> BudgetEntry:
        amount = Decimal(str(amount_usd))
        if not amount.is_finite():
            raise ValueError("the amount must be finite")
        if kind is BudgetEntryKind.RESET and amount <= 0:
            raise ValueError("a reset amount must be greater than zero")
        if kind is BudgetEntryKind.ADJUSTMENT and amount == 0:
            raise ValueError("an adjustment cannot be zero")
        when = created_at or datetime.now(UTC)
        entry = BudgetEntry(
            entry_id=uuid4().hex,
            kind=kind,
            amount_usd=amount,
            note=note,
            created_at=when,
        )
        with self._db():
            self._db().execute(
                "INSERT INTO budget_entries "
                "(entry_id, kind, amount_usd, note, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (entry.entry_id, entry.kind.value, str(amount), note, _iso(when)),
            )
        return entry

    def list_entries(self, after: datetime | None = None) -> list[BudgetEntry]:
        sql = "SELECT * FROM budget_entries"
        args: tuple = ()
        if after is not None:
            sql += " WHERE created_at > ?"
            args = (_iso(after),)
        sql += " ORDER BY created_at, rowid"
        return [
            BudgetEntry(
                entry_id=row["entry_id"],
                kind=BudgetEntryKind(row["kind"]),
                amount_usd=Decimal(row["amount_usd"]),
                note=row["note"],
                created_at=_time(row["created_at"]),
            )
            for row in self._db().execute(sql, args)
        ]

    def last_reset(self) -> BudgetEntry | None:
        row = self._db().execute(
            "SELECT * FROM budget_entries WHERE kind = 'reset' "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return BudgetEntry(
            entry_id=row["entry_id"],
            kind=BudgetEntryKind.RESET,
            amount_usd=Decimal(row["amount_usd"]),
            note=row["note"],
            created_at=_time(row["created_at"]),
        )

    def budget_records(
        self,
    ) -> tuple[BudgetEntry | None, list[BudgetEntry], list[StoredExecution]]:
        """Read all budget inputs from one SQLite snapshot."""
        database = self._db()
        with database:
            database.execute("BEGIN")
            reset = self.last_reset()
            after = reset.created_at if reset else None
            entries = self.list_entries()
            if reset:
                index = next(index for index, entry in enumerate(entries)
                             if entry.entry_id == reset.entry_id)
                entries = entries[index + 1:]
            return reset, entries, self.list_executions(after)

    # Executions and commissions

    def list_executions(
        self, after: datetime | None = None, *, account_id: str | None = None,
    ) -> list[StoredExecution]:
        sql = (
            "SELECT * FROM executions AS fill WHERE NOT EXISTS ("
            "SELECT 1 FROM executions AS newer WHERE newer.correction_group = fill.correction_group "
            "AND newer.account_id = fill.account_id AND newer.revision > fill.revision)"
        )
        args = []
        if after is not None:
            sql += " AND fill_time > ?"
            args.append(_iso(after))
        if account_id is not None:
            sql += " AND account_id = ?"
            args.append(account_id)
        sql += " ORDER BY fill_time, execution_id"
        return [self._load(row) for row in self._db().execute(sql, args)]

    def get_execution(self, execution_id: str) -> StoredExecution | None:
        row = self._db().execute(
            "SELECT * FROM executions WHERE execution_id = ?", (execution_id,)
        ).fetchone()
        return None if row is None else self._load(row)

    def record_execution(
        self,
        execution: Execution,
        account_id: str,
        fx_rate_to_usd: Decimal | None = None,
        fx_time: datetime | None = None,
        updated_at: datetime | None = None,
    ) -> StoredExecution:
        """Insert a fill, or add a late commission to an existing fill."""
        commission = execution.commission
        realized = commission.realized_pnl if commission else None
        realized_usd = (
            realized * fx_rate_to_usd
            if realized is not None and fx_rate_to_usd is not None else None
        )
        stored = StoredExecution(
            execution_id=execution.execution_id,
            broker_order_id=execution.broker_order_id,
            reference=execution.reference,
            account_id=account_id,
            instrument=execution.instrument,
            side=execution.side,
            quantity=execution.quantity,
            price=execution.price,
            currency=execution.instrument.currency,
            time=execution.time,
            commission_amount=commission.amount if commission else None,
            commission_currency=commission.currency if commission else None,
            realized_pnl=realized,
            realized_pnl_usd=realized_usd,
            fx_rate_to_usd=fx_rate_to_usd,
            fx_time=fx_time,
            status="complete" if commission else "fill_only",
            updated_at=updated_at or execution.time,
            correction_group=execution.correction_group,
            revision=execution.revision,
            durable_order_id=execution.durable_order_id,
        )
        database = self._db()
        with database:
            database.execute("BEGIN IMMEDIATE")
            existing = self.get_execution(execution.execution_id)
            if existing and existing.account_id and account_id and existing.account_id != account_id:
                raise PortfolioError("IBKR reported an execution ID already owned by another account")
            if existing is None:
                existing = stored.model_copy(update={
                    "commission_amount": None, "commission_currency": None,
                    "realized_pnl": None, "realized_pnl_usd": None,
                    "fx_rate_to_usd": None, "fx_time": None, "status": "fill_only",
                })
                database.execute(self._insert_sql(), self._values(existing))
            self._apply_pending(execution.execution_id)
            existing = self.get_execution(execution.execution_id)
            assert existing is not None
            self._merge(stored, existing)
            saved = self.get_execution(execution.execution_id)
            assert saved is not None
            return saved

    def record_commission(
        self,
        commission: Commission,
        fx_rate_to_usd: Decimal | None = None,
        fx_time: datetime | None = None,
        seen_at: datetime | None = None,
    ) -> StoredExecution | None:
        """Attach a commission to a fill, or park it until the fill arrives."""
        database = self._db()
        with database:
            database.execute("BEGIN IMMEDIATE")
            return self._record_commission(commission, fx_rate_to_usd, fx_time, seen_at)

    def _record_commission(
        self, commission: Commission, fx_rate_to_usd: Decimal | None,
        fx_time: datetime | None, seen_at: datetime | None,
    ) -> StoredExecution | None:
        existing = self.get_execution(commission.execution_id)
        if existing is None:
            when = seen_at or datetime.now(UTC)
            self._db().execute(
                "INSERT INTO pending_commissions "
                "(execution_id, amount, currency, realized_pnl, "
                " fx_rate_to_usd, fx_time, seen_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(execution_id) DO UPDATE SET realized_pnl = excluded.realized_pnl, "
                "fx_rate_to_usd = excluded.fx_rate_to_usd, fx_time = excluded.fx_time "
                "WHERE pending_commissions.currency = excluded.currency AND "
                "(pending_commissions.realized_pnl IS NULL AND excluded.realized_pnl IS NOT NULL "
                "OR pending_commissions.realized_pnl = excluded.realized_pnl "
                "AND pending_commissions.fx_rate_to_usd IS NULL AND excluded.fx_rate_to_usd IS NOT NULL)",
                (
                    commission.execution_id, str(commission.amount),
                    commission.currency, _text(commission.realized_pnl),
                    _text(fx_rate_to_usd), _iso(fx_time) if fx_time else None,
                    _iso(when),
                ),
            )
            return None

        realized_usd = (
            commission.realized_pnl * fx_rate_to_usd
            if commission.realized_pnl is not None and fx_rate_to_usd is not None
            else None
        )
        incoming = existing.model_copy(
            update={
                "commission_amount": commission.amount,
                "commission_currency": commission.currency,
                "realized_pnl": commission.realized_pnl,
                "realized_pnl_usd": realized_usd,
                "fx_rate_to_usd": fx_rate_to_usd if fx_rate_to_usd is not None
                else existing.fx_rate_to_usd,
                "fx_time": fx_time or existing.fx_time,
                "status": "complete",
                "updated_at": seen_at or datetime.now(UTC),
            }
        )
        self._merge(incoming, existing)
        return self.get_execution(commission.execution_id)

    def fill_missing_fx(
        self, rates: Mapping[str, Decimal], fx_time: datetime
    ) -> int:
        """Convert results that arrived before their exchange rate did."""
        count = 0
        database = self._db()
        rows = database.execute(
            "SELECT execution_id, commission_currency, realized_pnl FROM executions "
            "WHERE realized_pnl IS NOT NULL AND realized_pnl_usd IS NULL"
        ).fetchall()
        for row in rows:
            rate = rates.get(row["commission_currency"])
            if rate is None or rate <= 0:
                continue
            with database:
                changed = database.execute(
                    "UPDATE executions SET fx_rate_to_usd = ?, fx_time = ?, "
                    "realized_pnl_usd = ?, raw_status = 'complete' "
                    "WHERE execution_id = ? AND realized_pnl_usd IS NULL",
                    (
                        str(rate), _iso(fx_time),
                        str(Decimal(row["realized_pnl"]) * rate), row["execution_id"],
                    ),
                )
            count += changed.rowcount
        return count

    # Internal

    @staticmethod
    def _insert_sql() -> str:
        return (
            "INSERT INTO executions (execution_id, broker_order_id, reference, "
            "account_id, symbol, currency, instrument_kind, exchange, "
            "broker_instrument_id, side, quantity, price, fill_time, "
            "commission_amount, commission_currency, realized_pnl, "
            "realized_pnl_usd, fx_rate_to_usd, fx_time, raw_status, updated_at, "
            "correction_group, revision, durable_order_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )

    @staticmethod
    def _values(row: StoredExecution) -> tuple:
        return (
            row.execution_id, row.broker_order_id, row.reference, row.account_id,
            row.instrument.symbol, row.currency, row.instrument.kind.value,
            row.instrument.exchange, row.instrument.broker_id, row.side.value,
            str(row.quantity), str(row.price), _iso(row.time),
            _text(row.commission_amount), row.commission_currency,
            _text(row.realized_pnl), _text(row.realized_pnl_usd),
            _text(row.fx_rate_to_usd), _iso(row.fx_time) if row.fx_time else None,
            row.status, _iso(row.updated_at),
            row.correction_group, row.revision, row.durable_order_id,
        )

    @staticmethod
    def _load(row: sqlite3.Row) -> StoredExecution:
        return StoredExecution(
            execution_id=row["execution_id"],
            broker_order_id=row["broker_order_id"],
            reference=row["reference"],
            account_id=row["account_id"],
            instrument=Instrument(
                symbol=row["symbol"],
                currency=row["currency"],
                kind=InstrumentKind(row["instrument_kind"]),
                exchange=row["exchange"],
                broker_id=row["broker_instrument_id"],
            ),
            side=Side(row["side"]),
            quantity=Decimal(row["quantity"]),
            price=Decimal(row["price"]),
            currency=row["currency"],
            time=_time(row["fill_time"]),
            commission_amount=_decimal(row["commission_amount"]),
            commission_currency=row["commission_currency"],
            realized_pnl=_decimal(row["realized_pnl"]),
            realized_pnl_usd=_decimal(row["realized_pnl_usd"]),
            fx_rate_to_usd=_decimal(row["fx_rate_to_usd"]),
            fx_time=_time(row["fx_time"]) if row["fx_time"] else None,
            status=row["raw_status"],
            updated_at=_time(row["updated_at"]),
            correction_group=row["correction_group"],
            revision=row["revision"],
            durable_order_id=row["durable_order_id"],
        )

    def _merge(self, incoming: StoredExecution, existing: StoredExecution) -> None:
        """Never overwrite a fill or an already recorded commission."""
        updates: dict[str, object] = {}
        if not existing.account_id and incoming.account_id:
            updates["account_id"] = incoming.account_id
        if existing.reference is None and incoming.reference is not None:
            updates["reference"] = incoming.reference
        if existing.durable_order_id is None and incoming.durable_order_id is not None:
            updates["durable_order_id"] = incoming.durable_order_id
        if existing.commission_amount is None and incoming.commission_amount is not None:
            updates.update(
                commission_amount=str(incoming.commission_amount),
                commission_currency=incoming.commission_currency,
                realized_pnl=_text(incoming.realized_pnl),
                realized_pnl_usd=_text(incoming.realized_pnl_usd),
                fx_rate_to_usd=_text(incoming.fx_rate_to_usd),
                fx_time=_iso(incoming.fx_time) if incoming.fx_time else None,
                raw_status=incoming.status,
            )
        elif existing.realized_pnl is None and incoming.realized_pnl is not None:
            updates.update(
                realized_pnl=str(incoming.realized_pnl),
                realized_pnl_usd=_text(incoming.realized_pnl_usd),
                fx_rate_to_usd=_text(incoming.fx_rate_to_usd),
                fx_time=_iso(incoming.fx_time) if incoming.fx_time else None,
            )
        elif (
            existing.realized_pnl_usd is None
            and existing.realized_pnl == incoming.realized_pnl
            and existing.commission_currency == incoming.commission_currency
            and incoming.realized_pnl_usd is not None
        ):
            updates.update(
                realized_pnl_usd=str(incoming.realized_pnl_usd),
                fx_rate_to_usd=_text(incoming.fx_rate_to_usd),
                fx_time=_iso(incoming.fx_time) if incoming.fx_time else None,
            )
        if not updates:
            return
        updates["updated_at"] = _iso(incoming.updated_at)
        assignments = ", ".join(f"{name} = ?" for name in updates)
        self._db().execute(
            f"UPDATE executions SET {assignments} WHERE execution_id = ?",
            (*updates.values(), existing.execution_id),
        )

    def _apply_pending(self, execution_id: str) -> StoredExecution | None:
        database = self._db()
        pending = database.execute(
            "SELECT * FROM pending_commissions WHERE execution_id = ?",
            (execution_id,),
        ).fetchone()
        if pending is None:
            return None
        existing = self.get_execution(execution_id)
        assert existing is not None
        rate = _decimal(pending["fx_rate_to_usd"])
        realized = _decimal(pending["realized_pnl"])
        incoming = existing.model_copy(
            update={
                "commission_amount": Decimal(pending["amount"]),
                "commission_currency": pending["currency"],
                "realized_pnl": realized,
                "realized_pnl_usd": (
                    realized * rate if realized is not None and rate is not None else None
                ),
                "fx_rate_to_usd": rate if rate is not None else existing.fx_rate_to_usd,
                "fx_time": (
                    _time(pending["fx_time"]) if pending["fx_time"]
                    else existing.fx_time
                ),
                "status": "complete",
                "updated_at": _time(pending["seen_at"]),
            }
        )
        self._merge(incoming, existing)
        database.execute(
            "DELETE FROM pending_commissions WHERE execution_id = ?",
            (execution_id,),
        )
        return self.get_execution(execution_id)
