"""Import historical CSVs into a store of canonical minute bars."""

import os
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from itertools import batched
from pathlib import Path

from .csv_source import EASTERN, OHLCV_COLUMNS, FileError, RejectedRow, file_identity, read_rows

DATABASE_NAME = "historical.db"
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
BAR_FIELDS = tuple(column.lower() for column in OHLCV_COLUMNS)
BATCH_SIZE = 4096
SCHEMA = """
CREATE TABLE IF NOT EXISTS series (
    id INTEGER PRIMARY KEY,
    exchange TEXT NOT NULL,
    ticker TEXT NOT NULL,
    UNIQUE (exchange, ticker)
);
CREATE TABLE IF NOT EXISTS bars (
    series_id INTEGER NOT NULL REFERENCES series(id),
    minute INTEGER NOT NULL,
    ohlcv TEXT NOT NULL,
    collected INTEGER NOT NULL,
    PRIMARY KEY (series_id, minute)
) WITHOUT ROWID;
"""

PREFERRED = """
SELECT series_id, minute, min(ohlcv) AS ohlcv
FROM incoming GROUP BY series_id, minute
"""


@dataclass
class ImportSummary:
    files: int = 0
    failed: int = 0
    added: int = 0
    identical: int = 0
    conflicts: int = 0
    rejected: int = 0
    first_day: date | None = None
    last_day: date | None = None

    @property
    def status(self) -> str:
        if self.files == self.failed:
            return "failed"
        return "partial" if self.failed or self.rejected else "completed"

    @property
    def rows(self) -> int:
        return self.added + self.identical + self.conflicts + self.rejected


def _moment(minute: int) -> datetime:
    return EPOCH + timedelta(minutes=minute)


def _trading_day(minute: int) -> date:
    return _moment(minute).astimezone(EASTERN).date()


class HistoricalStore:
    def __init__(self, path: Path):
        self.path = path

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=60)
        self.db.row_factory = sqlite3.Row
        try:
            if self.db.execute("""
                SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'observations'
            """).fetchone():
                raise ValueError("This is a legacy historical database; move it with the data migrate command.")
            self.db.execute("PRAGMA journal_mode = WAL")
            self.db.execute("PRAGMA foreign_keys = ON")
            self.db.execute("PRAGMA cache_size = -65536")
            self.db.execute("PRAGMA temp_store = MEMORY")
            self.db.executescript(SCHEMA)
            self.db.execute("""
                CREATE TEMP TABLE incoming (
                    series_id INTEGER, minute INTEGER, line INTEGER, ohlcv TEXT NOT NULL,
                    PRIMARY KEY (series_id, minute, line)
                ) WITHOUT ROWID
            """)
        except BaseException:
            self.db.close()
            raise
        return self

    def __exit__(self, *_):
        self.db.close()

    def import_folder(
        self, folder: Path, report_issue: Callable[[dict], None] | None = None,
        progress: Callable[[int, int], None] | None = None,
    ) -> ImportSummary:
        """Commit one file at a time. Source rows and diagnostics are not stored."""
        root = folder.resolve(strict=True)
        if not root.is_dir():
            raise NotADirectoryError(root)

        def fail_walk(error: OSError) -> None:
            raise error

        paths = sorted(parent / name for parent, _, names in root.walk(on_error=fail_walk)
                       for name in names if Path(name).suffix.lower() == ".csv")
        paths.sort(key=lambda path: path.stem[-10:], reverse=True)
        summary = ImportSummary(files=len(paths))
        for index, path in enumerate(paths, 1):
            label = path.relative_to(root).as_posix()
            try:
                exchange, collected = file_identity(path.name)
                priority = collected.year * 10000 + collected.month * 100 + collected.day
                added, identical, conflicts, rejected, first, last = self._import_file(
                    path, label, exchange, priority, report_issue,
                )
            except (FileError, OSError) as error:
                summary.failed += 1
                if report_issue is not None:
                    report_issue({
                        "kind": "file_error", "path": label, "line": getattr(error, "line", None),
                        "reason": str(error),
                    })
            else:
                summary.added += added
                summary.identical += identical
                summary.conflicts += conflicts
                summary.rejected += rejected
                if rejected and added + identical + conflicts == 0:
                    summary.failed += 1
                if first is not None:
                    first_day, last_day = _trading_day(first), _trading_day(last)
                    summary.first_day = min(summary.first_day or first_day, first_day)
                    summary.last_day = max(summary.last_day or last_day, last_day)
            if progress is not None:
                progress(index, summary.files)
        return summary

    def _import_file(
        self, path: Path, label: str, exchange: str, priority: int,
        report_issue: Callable[[dict], None] | None,
    ) -> tuple[int, int, int, int, int | None, int | None]:
        with self.db, path.open(encoding="utf-8-sig", newline="") as text:
            before = os.fstat(text.fileno())
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("DELETE FROM incoming")
            symbols = dict(self.db.execute(
                "SELECT ticker, id FROM series WHERE exchange = ?", (exchange,),
            ))
            rejected = 0
            for batch in batched(read_rows(text), BATCH_SIZE):
                incoming = []
                for row in batch:
                    if isinstance(row, RejectedRow):
                        rejected += 1
                        if report_issue is not None:
                            report_issue({
                                "kind": "invalid_row", "path": label, "line": row.line,
                                "exchange": exchange, "ticker": row.ticker,
                                "timestamp": row.timestamp, "reason": row.reason,
                            })
                        continue
                    line, ticker, minute, values = row
                    if ticker not in symbols:
                        symbols[ticker] = self.db.execute(
                            "INSERT INTO series (exchange, ticker) VALUES (?, ?)",
                            (exchange, ticker),
                        ).lastrowid
                    incoming.append((symbols[ticker], minute, line, values))
                self.db.executemany("INSERT INTO incoming VALUES (?, ?, ?, ?)", incoming)

            after = os.fstat(text.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise FileError("source changed while being read; retry the import")

            added, matching, total, first, last = self.db.execute(f"""
                WITH comparison AS MATERIALIZED (
                    SELECT preferred.series_id, preferred.minute,
                           coalesce(bars.ohlcv, preferred.ohlcv) AS baseline,
                           bars.series_id IS NULL AS is_new
                    FROM ({PREFERRED}) AS preferred LEFT JOIN bars USING (series_id, minute)
                )
                SELECT (SELECT count(*) FROM comparison WHERE is_new),
                       count(*) FILTER (WHERE incoming.ohlcv = comparison.baseline),
                       count(*), min(incoming.minute), max(incoming.minute)
                FROM comparison JOIN incoming USING (series_id, minute)
            """).fetchone()
            self.db.execute(f"""
                INSERT INTO bars (series_id, minute, ohlcv, collected)
                SELECT series_id, minute, ohlcv, ? FROM ({PREFERRED}) WHERE true
                ON CONFLICT (series_id, minute) DO UPDATE
                SET ohlcv = excluded.ohlcv, collected = excluded.collected
                WHERE excluded.collected > bars.collected
                   OR (excluded.collected = bars.collected AND excluded.ohlcv < bars.ohlcv)
            """, (priority,))
            self.db.execute("DELETE FROM incoming")
        identical = matching - added
        conflicts = total - matching
        if conflicts and report_issue is not None:
            report_issue({
                "kind": "conflict", "path": label, "exchange": exchange, "rows": conflicts,
                "action": "kept the preferred bar for each minute",
            })
        return added, identical, conflicts, rejected, first, last

    def bars(self, exchange: str, ticker: str, start: datetime, end: datetime) -> Iterator[dict]:
        """Stream canonical bars for a series in the half-open time range [start, end)."""
        return read_bars(self.db, exchange, ticker, start, end)


def read_bars(
    db: sqlite3.Connection, exchange: str, ticker: str, start: datetime, end: datetime,
) -> Iterator[dict]:
    if start.utcoffset() is None or end.utcoffset() is None:
        raise ValueError("bar range requires time zones")
    rows = db.execute("""
        SELECT s.exchange, s.ticker, b.minute, b.ohlcv
        FROM series AS s JOIN bars AS b ON b.series_id = s.id
        WHERE s.exchange = ? AND s.ticker = ? AND b.minute >= ? AND b.minute < ?
        ORDER BY b.minute
    """, (exchange.upper(), ticker.upper(), start.timestamp() / 60, end.timestamp() / 60))
    for row in rows:
        bar = dict(row)
        bar["timestamp"] = _moment(bar.pop("minute")).isoformat()
        bar.update(zip(BAR_FIELDS, bar.pop("ohlcv").split(",")))
        yield bar
