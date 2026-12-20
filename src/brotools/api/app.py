"""The backend API: settings, IBKR connection, account and live stream.

Every error has the same shape: ``{"error": "...", "problems": ["...", ...]}``.
"""

import asyncio
import logging
import sqlite3
import threading
from contextlib import asynccontextmanager, closing
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

from anyio import create_task_group
from fastapi import APIRouter, Body, FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator
from starlette.exceptions import HTTPException

from .. import __version__
from ..broker import (
    INSTRUMENT_SYMBOL_PATTERN,
    BrokerError,
    ConnectionState,
    ConnectionStatus,
    Instrument,
    NotConnectedError,
)
from ..broker.models import AccountType
from ..calendar import Clock, RealClock
from ..calendar.sessions import NEW_YORK, RegularSession, us_regular_session
from ..common.history import save_and_record
from ..common.logs import LOG_FOLDER
from ..common.settings import (
    DEFAULT_PATH,
    PROJECT_ROOT,
    ApiSettings,
    Settings,
    SettingsError,
    check_warnings,
    load_settings,
    parse_settings,
)
from ..data.historical import DATABASE_NAME
from ..data.replay import ReplayService
from ..journal.models import (
    JournalNote, JournalOverview, NoteInput, PaperAccountId, Proposal, ProposalId, TradeJournal,
)
from ..journal.service import overview, trade_details
from ..journal.store import JournalConflict
from ..portfolio.models import AccountView
from ..portfolio.service import PortfolioService
from ..portfolio.store import PortfolioError, PortfolioStore
from ..risk.instruments import listing_block_reason
from ..risk.preview import TradePreview, TradePreviewRequest
from ..scanner.history import DATABASE_NAME as SCAN_DATABASE_NAME, ScanConflict, ScanStore
from ..scanner.runs import ScanRuns
from ..scanner.service import WatchlistScanner
from .historical import historical_router
from .replay import replay_router
from .runtime import AccountRuntime
from .scans import router as scans_router
from .security import LocalOnly

# The only address the backend listens on (plan M0, decision D4).
HOST = "127.0.0.1"

# Settings shown by the API that only editing the file can change.
READ_ONLY = ("account.paper_order_verification", "canada.block_api_orders", "api.port", "api.web_origins")

log = logging.getLogger(__name__)


class Warn(BaseModel):
    setting: str
    message: str


class InstrumentMatch(BaseModel):
    instrument: Instrument
    block_reason: str | None


class Status(BaseModel):
    name: str
    version: str
    time: AwareDatetime
    started_at: AwareDatetime
    account_mode: str | None  # None while the settings file is invalid
    broker: Literal["not_connected", "connecting", "connected"]
    connection: ConnectionStatus
    settings_ok: bool
    problems: list[str]
    warnings: list[Warn]


class SettingsView(BaseModel):
    settings: Settings
    warnings: list[Warn]
    read_only: list[str]


class ChangeView(BaseModel):
    setting: str
    old: Any
    new: Any


class SettingsUpdate(SettingsView):
    changed: list[ChangeView]


class BudgetReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(default="", max_length=1000)

    @field_validator("note")
    @classmethod
    def valid_text(cls, value: str) -> str:
        try:
            value.encode("utf-8")
        except UnicodeError:
            raise ValueError("note must be valid Unicode") from None
        return value


class BudgetAdjustment(BudgetReset):
    amount_usd: Decimal = Field(allow_inf_nan=False, max_digits=18)

    @field_validator("amount_usd")
    @classmethod
    def nonzero(cls, value: Decimal) -> Decimal:
        if not value:
            raise ValueError("amount_usd cannot be zero")
        return value


class ApiError(Exception):
    def __init__(self, status: int, message: str, problems: list[str] | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.problems = problems or []


def create_app(
    api: ApiSettings,
    settings_path: Path = DEFAULT_PATH,
    log_folder: Path = LOG_FOLDER,
    clock: Clock | None = None,
    *,
    portfolio_path: Path | None = None,
    scan_path: Path | None = None,
    simulated: bool = False,
) -> FastAPI:
    """Build the application. ``api`` is fixed until the backend restarts.

    Other settings are read from the file at each request, so edits made by hand
    show without a restart.
    """
    clock = clock or RealClock()
    started_at = clock.now()
    # One change at a time: several front ends may be open.
    lock = threading.Lock()
    disconnected = ConnectionStatus(
        state=ConnectionState.DISCONNECTED,
        account_type=AccountType.SIMULATED if simulated else AccountType.UNKNOWN,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings = load_settings(settings_path)
        data_path = portfolio_path.parent if portfolio_path is not None else PROJECT_ROOT / "DATA"
        with closing(ScanStore(scan_path or data_path / SCAN_DATABASE_NAME)) as scans:
            if simulated:
                replay = ReplayService()
                app.state.replay = replay
                app.state.scan_runs = ScanRuns(scans, clock, None)
                try:
                    yield
                finally:
                    await replay.shutdown()
                return
            portfolio = (
                PortfolioService(PortfolioStore(portfolio_path), settings, clock)
                if portfolio_path is not None else PortfolioService.from_settings(settings, clock)
            )
            try:
                runtime = AccountRuntime(settings, portfolio, lambda: load_settings(settings_path))
                runs = ScanRuns(scans, clock, WatchlistScanner(runtime.broker, clock))
                app.state.scan_runs = runs
                app.state.account_runtime = runtime
                app.state.loop = asyncio.get_running_loop()
                task = asyncio.create_task(runtime.run())
                runtime.supervisor.start()
                try:
                    yield
                finally:
                    try:
                        await runs.shutdown()
                    finally:
                        await runtime.stop(task)
            finally:
                portfolio.close()

    app = FastAPI(
        title="BroTraders",
        version=__version__,
        lifespan=lifespan,
        # The interactive documentation pages load scripts from the internet.
        docs_url=None,
        redoc_url=None,
        telemetry={"tracing": False, "metrics": False, "logs": False,
                   "auto_configure": False},
    )

    def current() -> Settings:
        try:
            return load_settings(settings_path)
        except SettingsError as error:
            raise ApiError(
                409, "The settings file is invalid. Correct it first", error.problems
            ) from None

    def historical_path() -> Path:
        return current().data.historical_path / DATABASE_NAME

    app.include_router(historical_router(historical_path))
    app.include_router(scans_router)
    if simulated:
        app.include_router(replay_router(lambda: app.state.replay, historical_path))

    def warnings_of(settings: Settings) -> list[Warn]:
        return [Warn(**asdict(warning)) for warning in check_warnings(settings)]

    def view(settings: Settings) -> dict:
        return {
            "settings": settings,
            "warnings": warnings_of(settings),
            "read_only": list(READ_ONLY),
        }

    @app.get("/api/status")
    def status() -> Status:
        settings, problems = None, []
        try:
            settings = load_settings(settings_path)
        except SettingsError as error:
            problems = error.problems
        runtime = getattr(app.state, "account_runtime", None)
        connection = runtime.broker.status if runtime else disconnected
        return Status(
            name="BroTraders",
            version=__version__,
            time=clock.now(),
            started_at=started_at,
            account_mode=("simulated" if simulated else settings.account.mode) if settings else None,
            broker="not_connected" if connection.state is ConnectionState.DISCONNECTED
            else connection.state.value,
            connection=connection,
            settings_ok=settings is not None,
            problems=problems,
            warnings=warnings_of(settings) if settings else [],
        )

    paper = APIRouter(prefix="/api")

    def account_runtime() -> AccountRuntime:
        return app.state.account_runtime

    def account_settings(runtime: AccountRuntime) -> Settings:
        # A broken settings edit must not hide last known account data.
        try:
            return load_settings(settings_path)
        except SettingsError:
            return runtime.portfolio.settings

    @paper.get("/account")
    async def account() -> AccountView:
        runtime = account_runtime()
        return runtime.view(account_settings(runtime))

    @paper.get("/instruments")
    async def instruments(
        symbol: Annotated[str, Query(pattern=INSTRUMENT_SYMBOL_PATTERN)],
    ) -> list[InstrumentMatch]:
        try:
            matches = await account_runtime().broker.find_instruments(symbol)
        except NotConnectedError as error:
            raise ApiError(503, str(error)) from error
        except BrokerError as error:
            raise ApiError(502, str(error)) from error
        return [
            InstrumentMatch(instrument=instrument, block_reason=listing_block_reason(instrument))
            for instrument in matches
        ]

    @app.get("/api/sessions/us")
    def us_session() -> RegularSession:
        return us_regular_session(clock)

    @paper.post("/trades/preview")
    async def preview_trade(body: TradePreviewRequest) -> TradePreview:
        return await account_runtime().preview(body, current())

    @paper.post("/trades/proposals", status_code=201)
    async def save_trade_proposal(body: TradePreviewRequest) -> Proposal:
        return await account_runtime().propose(body, current())

    @paper.post("/trades/proposals/{account_id}/{proposal_id}/approve", status_code=202)
    async def approve_trade_proposal(account_id: PaperAccountId, proposal_id: ProposalId) -> Proposal:
        runtime = account_runtime()
        if runtime.journal.proposal(account_id, proposal_id) is None:
            raise ApiError(404, "Trade proposal was not found for this paper account")
        return await runtime.approve(account_id, proposal_id, current())

    @paper.get("/journal/{account_id}")
    async def journal(
        account_id: PaperAccountId,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> JournalOverview:
        day = clock.now().astimezone(NEW_YORK).date()
        return overview(account_runtime().journal, account_id, day, limit, offset)

    @paper.get("/journal/{account_id}/{proposal_id}")
    async def journal_trade(account_id: PaperAccountId, proposal_id: ProposalId) -> TradeJournal:
        entry = trade_details(account_runtime().journal, account_id, proposal_id)
        if entry is None:
            raise ApiError(404, "Trade proposal was not found for this paper account")
        return entry

    @paper.post("/journal/{account_id}/{proposal_id}/notes", status_code=201)
    async def save_trade_note(
        account_id: PaperAccountId, proposal_id: ProposalId, body: NoteInput,
    ) -> JournalNote:
        note = account_runtime().journal.add_note(account_id, proposal_id, body.text, clock.now())
        if note is None:
            raise ApiError(404, "Trade proposal was not found for this paper account")
        return note

    @paper.post("/broker/connect")
    async def connect() -> ConnectionStatus:
        runtime = account_runtime()
        await runtime.connect()
        return runtime.broker.status

    @paper.post("/broker/disconnect")
    async def disconnect() -> ConnectionStatus:
        runtime = account_runtime()
        await runtime.disconnect()
        return runtime.broker.status

    @paper.post("/budget/reset")
    async def reset(body: BudgetReset | None = None) -> AccountView:
        runtime = account_runtime()
        settings = current()
        runtime.portfolio.settings = settings
        runtime.portfolio.reset(body.note if body else "")
        runtime.notify()
        return runtime.view(settings)

    @paper.post("/budget/adjustment")
    async def adjust(body: BudgetAdjustment) -> AccountView:
        runtime = account_runtime()
        settings = current()
        runtime.portfolio.adjust(body.amount_usd, body.note)
        runtime.notify()
        return runtime.view(settings)

    @paper.websocket("/stream")
    async def stream(socket: WebSocket) -> None:
        runtime = account_runtime()
        await socket.accept()
        queue = asyncio.Queue(maxsize=1)
        runtime.subscribe(queue)

        try:
            async with create_task_group() as workers:
                async def send_snapshots() -> None:
                    try:
                        while True:
                            await queue.get()
                            view = runtime.view(account_settings(runtime))
                            await socket.send_json({"type": "snapshot", "data": view.model_dump(mode="json")})
                    except WebSocketDisconnect:
                        pass
                    except (PortfolioError, sqlite3.Error):
                        log.exception("The live stream could not read the portfolio")
                        await socket.close(code=1011, reason="Portfolio unavailable")
                    finally:
                        workers.cancel_scope.cancel()

                workers.start_soon(send_snapshots)
                while (await socket.receive())["type"] != "websocket.disconnect":
                    pass
                workers.cancel_scope.cancel()
        finally:
            runtime.unsubscribe(queue)

    if not simulated:
        app.include_router(paper)

    @app.get("/api/settings")
    def read_settings() -> SettingsView:
        return SettingsView(**view(current()))

    @app.patch("/api/settings")
    def update_settings(
        changes: Annotated[dict[str, Any], Body()],
    ) -> SettingsUpdate:
        """Change the settings given; all others keep their values.

        Nothing is saved unless the whole result is valid.
        """
        with lock:
            before = current()
            try:
                after = parse_settings(
                    _merge(before.model_dump(), changes), "the request"
                )
            except SettingsError as error:
                raise ApiError(422, "Invalid settings", error.problems) from None

            locked = [
                name for name in READ_ONLY if _get(before, name) != _get(after, name)
            ]
            if locked:
                raise ApiError(
                    403,
                    "These settings can only be changed in the settings file",
                    locked,
                )

            recorded = []
            if after != before:
                try:
                    recorded = save_and_record(
                        after, settings_path, log_folder, clock
                    )
                except SettingsError as error:  # the file changed meanwhile
                    raise ApiError(
                        409, "The settings file is invalid", error.problems
                    ) from None
                except (OSError, UnicodeError) as error:
                    log.error("Cannot save the settings: %s", error)
                    raise ApiError(
                        500,
                        "Saving failed. Read the settings to see what was saved",
                        [str(error)],
                    ) from None
                logging.getLogger("brotools").setLevel(after.log.level.upper())
                for warning in check_warnings(after):
                    log.warning("%s", warning.message)
                runtime = getattr(app.state, "account_runtime", None)
                if runtime is not None:
                    app.state.loop.call_soon_threadsafe(runtime.notify)

        return SettingsUpdate(
            **view(after),
            changed=[ChangeView(setting=c.setting, old=c.old, new=c.new)
                     for c in recorded],
        )

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError) -> JSONResponse:
        return _error(error.status, error.message, error.problems)

    @app.exception_handler(ScanConflict)
    @app.exception_handler(JournalConflict)
    async def conflict(request: Request, error: JournalConflict | ScanConflict) -> JSONResponse:
        return _error(409, str(error))

    @app.exception_handler(RequestValidationError)
    async def bad_request(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        if request.url.path == "/api/settings":
            return _error(422, "The request body must be a JSON object of settings")
        return _error(422, "Invalid request", [
            f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in error.errors()
        ])

    @app.exception_handler(PortfolioError)
    @app.exception_handler(sqlite3.Error)
    async def portfolio_error(request: Request, error: Exception) -> JSONResponse:
        if request.url.path.startswith("/api/scans/"):
            log.error("Cannot use scan storage: %s", error)
            return _error(503, "The local scan database is unavailable")
        log.error("Cannot use the portfolio: %s", error)
        return _error(503, "The local portfolio is unavailable")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        return _error(error.status_code, str(error.detail))

    # The last one added runs first: LocalOnly checks every request, then CORS
    # lets the web client's pages read the answers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=api.web_origins,
        allow_methods=["GET", "PATCH", "POST", "PUT"],
        allow_headers=["Content-Type"],
    )
    app.add_middleware(LocalOnly, port=api.port, web_origins=api.web_origins)
    return app


def _error(status: int, message: str, problems: list[str] | None = None):
    return JSONResponse({"error": message, "problems": problems or []}, status)


def _merge(current: dict, changes: dict) -> dict:
    """``current`` with ``changes`` applied, section by section."""
    merged = dict(current)
    for name, value in changes.items():
        if isinstance(value, dict) and isinstance(merged.get(name), dict):
            merged[name] = _merge(merged[name], value)
        else:
            merged[name] = value  # validation rejects what does not fit
    return merged


def _get(settings: Settings, dotted: str) -> Any:
    value: Any = settings
    for name in dotted.split("."):
        value = getattr(value, name)
    return value
