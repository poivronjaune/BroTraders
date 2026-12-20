"""Local watchlist, named profile and immutable scan-run records."""

import sqlite3
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field, StringConstraints

from .models import ScanModel, ScanProfile, ScanResult, WatchlistEntry

DATABASE_NAME = "scans.db"
ProfileName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Watchlist = Annotated[tuple[WatchlistEntry, ...], Field(max_length=50)]
Revision = Annotated[int, Field(ge=0, strict=True)]


class ScanConflict(Exception):
    """A concurrent scan or edit needs user attention."""


class SavedWatchlist(ScanModel):
    entries: Watchlist = ()
    revision: Revision = 0


class ProfileInput(ScanModel):
    name: ProfileName
    criteria: ScanProfile


class ProfileEdit(ProfileInput):
    revision: Revision


class SavedProfile(ProfileEdit):
    profile_id: UUID


class RunInput(ScanModel):
    run_id: UUID
    label: ProfileName | None = None
    criteria: ScanProfile


class RunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"


class RunSummary(ScanModel):
    run_id: UUID
    label: str | None
    status: RunStatus
    started_at: AwareDatetime
    completed_at: AwareDatetime | None = None


class SavedRun(RunSummary):
    criteria: ScanProfile
    result: ScanResult | None = None
    error: str | None = None


SCHEMA = """
CREATE TABLE IF NOT EXISTS scan_watchlist (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_profiles (
    profile_id TEXT PRIMARY KEY,
    name_key TEXT NOT NULL UNIQUE,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_runs (
    run_id TEXT PRIMARY KEY,
    label TEXT,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    criteria TEXT NOT NULL,
    result TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS scan_runs_recent ON scan_runs(started_at DESC, run_id DESC);
CREATE UNIQUE INDEX IF NOT EXISTS scan_runs_one_active ON scan_runs(status) WHERE status = 'running';
"""


class ScanStore:
    def __init__(self, path: Path):
        self.path = path
        self._connection: sqlite3.Connection | None = None

    @property
    def _db(self) -> sqlite3.Connection:
        if self._connection is not None:
            return self._connection
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise sqlite3.OperationalError(str(error)) from error
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            connection.executescript(SCHEMA)
        except sqlite3.Error:
            connection.close()
            raise
        self._connection = connection
        return connection

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def watchlist(self) -> SavedWatchlist:
        row = self._db.execute("SELECT body FROM scan_watchlist WHERE id = 1").fetchone()
        return SavedWatchlist.model_validate_json(row["body"]) if row else SavedWatchlist()

    def save_watchlist(self, watchlist: SavedWatchlist) -> SavedWatchlist:
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if self.watchlist().revision != watchlist.revision:
                raise ScanConflict("The watchlist changed in another tab; reload it before saving")
            saved = SavedWatchlist(entries=watchlist.entries, revision=watchlist.revision + 1)
            self._db.execute(
                "INSERT INTO scan_watchlist VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET body=excluded.body",
                (saved.model_dump_json(),),
            )
        return saved

    def profiles(self) -> list[SavedProfile]:
        return [
            SavedProfile.model_validate_json(row["body"])
            for row in self._db.execute("SELECT body FROM scan_profiles ORDER BY name_key")
        ]

    def create_profile(self, profile: ProfileInput) -> SavedProfile:
        saved = SavedProfile(**profile.model_dump(), revision=1, profile_id=uuid4())
        with self._db:
            cursor = self._db.execute(
                "INSERT INTO scan_profiles VALUES (?, ?, ?) ON CONFLICT(name_key) DO NOTHING",
                (str(saved.profile_id), saved.name.casefold(), saved.model_dump_json()),
            )
            if not cursor.rowcount:
                raise ScanConflict("A profile with that name already exists")
        return saved

    def update_profile(self, profile_id: UUID, edit: ProfileEdit) -> SavedProfile | None:
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute(
                "SELECT body FROM scan_profiles WHERE profile_id = ?", (str(profile_id),),
            ).fetchone()
            if row is None:
                return None
            if SavedProfile.model_validate_json(row["body"]).revision != edit.revision:
                raise ScanConflict("The profile changed in another tab; reload it before saving")
            saved = SavedProfile(
                name=edit.name, criteria=edit.criteria, revision=edit.revision + 1, profile_id=profile_id,
            )
            try:
                self._db.execute(
                    "UPDATE scan_profiles SET name_key = ?, body = ? WHERE profile_id = ?",
                    (saved.name.casefold(), saved.model_dump_json(), str(profile_id)),
                )
            except sqlite3.IntegrityError as error:
                raise ScanConflict("A profile with that name already exists") from error
        return saved

    def runs(self, limit: int, offset: int) -> list[RunSummary]:
        return [
            RunSummary.model_validate(dict(row))
            for row in self._db.execute(
                "SELECT run_id, label, status, started_at, completed_at FROM scan_runs "
                "ORDER BY started_at DESC, run_id DESC LIMIT ? OFFSET ?", (limit, offset),
            )
        ]

    def run(self, run_id: UUID) -> SavedRun | None:
        row = self._db.execute("SELECT * FROM scan_runs WHERE run_id = ?", (str(run_id),)).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["criteria"] = ScanProfile.model_validate_json(row["criteria"])
        if row["result"] is not None:
            data["result"] = ScanResult.model_validate_json(row["result"])
        return SavedRun.model_validate(data)

    def claim(self, request: RunInput, now: datetime) -> SavedRun:
        saved = SavedRun(**request.model_dump(), status=RunStatus.RUNNING, started_at=now)
        with self._db:
            try:
                self._db.execute(
                    "INSERT INTO scan_runs (run_id, label, status, started_at, criteria) VALUES (?, ?, ?, ?, ?)",
                    (str(saved.run_id), saved.label, saved.status, now.isoformat(), saved.criteria.model_dump_json()),
                )
            except sqlite3.IntegrityError as error:
                raise ScanConflict("A scan is already running; open it from scan history") from error
        return saved

    def finish(
        self, run_id: UUID, status: RunStatus, now: datetime, *,
        result: ScanResult | None = None, error: str | None = None,
    ) -> None:
        with self._db:
            self._db.execute(
                "UPDATE scan_runs SET status = ?, completed_at = ?, result = ?, error = ? "
                "WHERE run_id = ? AND status = 'running'",
                (status, now.isoformat(), result.model_dump_json() if result else None, error, str(run_id)),
            )

    def recover_interrupted(self, now: datetime) -> None:
        with self._db:
            self._db.execute(
                "UPDATE scan_runs SET status = 'failed', completed_at = ?, error = ? WHERE status = 'running'",
                (now.isoformat(), "The backend stopped before the scan completed"),
            )
