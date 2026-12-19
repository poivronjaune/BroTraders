"""Public queries for imported market data."""

import logging
import sqlite3
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from ..data.quality import catalog, coverage, open_history

log = logging.getLogger(__name__)


@contextmanager
def historical_database(path: Path):
    if not path.is_file():
        raise HTTPException(404, "No historical database. Import a monthly archive first.")
    try:
        with open_history(path) as db:
            db.execute("BEGIN")  # Counts and detail must come from the same SQLite snapshot.
            yield db
    except sqlite3.Error as error:
        log.warning("Historical database unavailable: %s", error)
        raise HTTPException(503, "The historical database is unavailable.") from error


def historical_router(database_path: Callable[[], Path]) -> APIRouter:
    router = APIRouter(prefix="/api/historical")

    @router.get("/catalog")
    def read_catalog() -> dict:
        with historical_database(database_path()) as db:
            return catalog(db)

    @router.get("/quality")
    def read_quality(
        start: date, end: date,
        exchange: Annotated[str, Query(max_length=40)] = "",
        ticker: Annotated[str, Query(max_length=80)] = "",
    ) -> dict:
        try:
            with historical_database(database_path()) as db:
                return coverage(db, start, end, exchange.strip().upper(), ticker.strip().upper())
        except (ValueError, OverflowError) as error:
            raise HTTPException(422, str(error)) from error

    return router
