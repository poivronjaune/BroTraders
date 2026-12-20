"""Public watchlist, profile and run-history endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request

from ..broker import AccountType, ConnectionState
from ..scanner.history import (
    ProfileEdit, ProfileInput, RunInput, RunSummary, SavedProfile, SavedRun, SavedWatchlist,
)
from ..scanner.runs import ScanRuns


def _runs(request: Request) -> ScanRuns:
    return request.app.state.scan_runs


router = APIRouter(prefix="/api/scans")


@router.get("/watchlist")
async def watchlist(request: Request) -> SavedWatchlist:
    return _runs(request).store.watchlist()


@router.put("/watchlist")
async def save_watchlist(request: Request, body: SavedWatchlist) -> SavedWatchlist:
    return _runs(request).store.save_watchlist(body)


@router.get("/profiles")
async def profiles(request: Request) -> list[SavedProfile]:
    return _runs(request).store.profiles()


@router.post("/profiles", status_code=201)
async def create_profile(request: Request, body: ProfileInput) -> SavedProfile:
    return _runs(request).store.create_profile(body)


@router.put("/profiles/{profile_id}")
async def update_profile(request: Request, profile_id: UUID, body: ProfileEdit) -> SavedProfile:
    saved = _runs(request).store.update_profile(profile_id, body)
    if saved is None:
        raise HTTPException(404, "Scan profile not found")
    return saved


@router.get("/runs")
async def history(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[RunSummary]:
    return _runs(request).store.runs(limit, offset)


@router.post("/runs", status_code=202)
async def start_run(request: Request, body: RunInput) -> SavedRun:
    runs = _runs(request)
    existing = runs.existing(body)
    if existing is not None:
        return existing
    runtime = getattr(request.app.state, "account_runtime", None)
    if runtime is None:
        raise HTTPException(409, "Fresh scans are unavailable in simulated mode")
    status = runtime.broker.status
    if status.state is not ConnectionState.CONNECTED or status.account_type is not AccountType.PAPER or status.message:
        raise HTTPException(503, status.message or "Connect to IBKR paper before starting a scan")
    return runs.start(body)


@router.get("/runs/{run_id}")
async def read_run(request: Request, run_id: UUID) -> SavedRun:
    saved = _runs(request).store.run(run_id)
    if saved is None:
        raise HTTPException(404, "Scan run not found")
    return saved
