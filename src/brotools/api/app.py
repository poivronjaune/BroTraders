"""The backend API (M0-T5): status, read settings and update settings.

Every error has the same shape: ``{"error": "...", "problems": ["...", ...]}``.
"""

import logging
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Body, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel
from starlette.exceptions import HTTPException

from .. import __version__
from ..calendar import Clock, RealClock
from ..common.history import save_and_record
from ..common.logs import LOG_FOLDER
from ..common.settings import (
    DEFAULT_PATH,
    ApiSettings,
    Settings,
    SettingsError,
    check_warnings,
    load_settings,
    parse_settings,
)
from .security import LocalOnly

# The only address the backend listens on (plan M0, decision D4).
HOST = "127.0.0.1"

# Settings shown by the API that only editing the file can change.
READ_ONLY = ("canada.block_api_orders", "api.port", "api.web_origins")

log = logging.getLogger(__name__)


class Warn(BaseModel):
    setting: str
    message: str


class Status(BaseModel):
    name: str
    version: str
    time: AwareDatetime
    started_at: AwareDatetime
    account_mode: str | None  # None while the settings file is invalid
    broker: Literal["not_connected"]  # the IBKR connection arrives in M1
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
) -> FastAPI:
    """Build the application. ``api`` is fixed until the backend restarts.

    Other settings are read from the file at each request, so edits made by hand
    show without a restart.
    """
    clock = clock or RealClock()
    started_at = clock.now()
    # One change at a time: several front ends may be open.
    lock = threading.Lock()

    app = FastAPI(
        title="BroTraders",
        version=__version__,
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
        return Status(
            name="BroTraders",
            version=__version__,
            time=clock.now(),
            started_at=started_at,
            account_mode=settings.account.mode if settings else None,
            broker="not_connected",
            settings_ok=settings is not None,
            problems=problems,
            warnings=warnings_of(settings) if settings else [],
        )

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

        return SettingsUpdate(
            **view(after),
            changed=[ChangeView(setting=c.setting, old=c.old, new=c.new)
                     for c in recorded],
        )

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError) -> JSONResponse:
        return _error(error.status, error.message, error.problems)

    @app.exception_handler(RequestValidationError)
    async def bad_request(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        return _error(422, "The request body must be a JSON object of settings")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        return _error(error.status_code, str(error.detail))

    # The last one added runs first: LocalOnly checks every request, then CORS
    # lets the web client's pages read the answers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=api.web_origins,
        allow_methods=["GET", "PATCH"],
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
