"""Move canonical bars out of the legacy source-observation database."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from .historical import SCHEMA


def move_legacy_database(source: Path, destination: Path) -> int:
    """Publish a verified compact database before removing the closed legacy file."""
    source = source.resolve(strict=True)
    if destination.exists():
        raise FileExistsError(destination)
    if any(source.with_name(source.name + suffix).exists() for suffix in ("-wal", "-journal", "-shm")):
        raise ValueError("Close the legacy database before moving it.")
    original = source.stat()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, prefix="historical.db-migration-", delete=False) as file:
        temporary = Path(file.name)
    try:
        with closing(sqlite3.connect(temporary, uri=True)) as db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA cache_size = -131072")
            db.execute("ATTACH DATABASE ? AS legacy", (source.as_uri() + "?mode=ro&immutable=1",))
            db.execute("PRAGMA legacy.cache_size = -131072")
            db.executescript(SCHEMA)
            with db:
                expected = db.execute("SELECT count(*) FROM legacy.bars").fetchone()[0]
                db.execute("""
                    INSERT INTO main.series
                    SELECT id, exchange, ticker FROM legacy.series
                """)
                copied = db.execute("""
                    INSERT INTO main.bars (series_id, minute, ohlcv, collected)
                    SELECT bar.series_id, bar.minute, observation.ohlcv,
                           CAST(replace(source.collection_date, '-', '') AS INTEGER)
                    FROM legacy.bars AS bar
                    JOIN legacy.observations AS observation
                         ON (observation.revision_id, observation.line) = (bar.revision_id, bar.line)
                    JOIN legacy.revisions AS revision ON revision.id = bar.revision_id
                    JOIN legacy.sources AS source ON source.id = revision.source_id
                    ORDER BY bar.series_id, bar.minute
                """).rowcount
                if copied != expected:
                    raise ValueError(f"Expected {expected:,} canonical bars but copied {copied:,}.")
            if db.execute("PRAGMA main.quick_check").fetchone()[0] != "ok":
                raise ValueError("The copied historical database did not pass SQLite's integrity check.")
        current = source.stat()
        if (current.st_size, current.st_mtime_ns) != (original.st_size, original.st_mtime_ns):
            raise ValueError("The legacy database changed during the move. Close it and retry.")
        os.link(temporary, destination)  # Atomically publish without replacing an existing database.
        source.unlink()
        return copied
    finally:
        temporary.unlink(missing_ok=True)
