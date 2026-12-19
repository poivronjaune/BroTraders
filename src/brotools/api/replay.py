"""Simulated replay commands and reconnectable snapshots."""

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Literal

from anyio import create_task_group
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator
from starlette.concurrency import run_in_threadpool

from ..data.replay import ReplayConflict, ReplayService, load_replay
from .historical import historical_database

SNAPSHOT_JSON = TypeAdapter(dict)


class ReplaySelection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    exchange: str = Field(min_length=1, max_length=40)
    ticker: str = Field(min_length=1, max_length=80)
    day: date


class ReplayControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["play", "pause", "step", "speed", "restart"]
    speed: float | None = Field(default=None, ge=0.5, le=600, strict=True)

    @model_validator(mode="after")
    def validate_speed(self):
        if (self.action == "speed") != (self.speed is not None):
            raise ValueError("Only the speed control takes a speed value.")
        return self


def replay_router(current_replay: Callable[[], ReplayService], database_path: Callable[[], Path]) -> APIRouter:
    router = APIRouter(prefix="/api/replay")

    def select(selection: ReplaySelection):
        with historical_database(database_path()) as db:
            return load_replay(db, selection.exchange.upper(), selection.ticker.upper(), selection.day)

    @router.post("", status_code=201)
    async def open_replay(selection: ReplaySelection) -> dict:
        try:
            return await current_replay().open(await run_in_threadpool(select, selection))
        except ReplayConflict as error:
            raise HTTPException(409, str(error)) from error
        except (ValueError, OverflowError) as error:
            raise HTTPException(422, str(error)) from error

    @router.get("")
    async def read_replay() -> dict:
        state = await current_replay().state()
        if state is None:
            raise HTTPException(404, "No replay session is open.")
        return state

    @router.post("/{session_id}/control")
    async def control(session_id: str, body: ReplayControl) -> dict:
        try:
            return await current_replay().control(session_id, body.action, body.speed)
        except ReplayConflict as error:
            raise HTTPException(409, str(error)) from error

    @router.websocket("/stream")
    async def stream(socket: WebSocket) -> None:
        service = current_replay()
        await socket.accept()
        async with create_task_group() as workers:
            async def send_snapshots() -> None:
                sequence = -1
                try:
                    while True:
                        sequence, state = await service.updates(sequence)
                        await socket.send_json(SNAPSHOT_JSON.dump_python({
                            "type": "snapshot", "sequence": sequence, "data": state,
                        }, mode="json"))
                except (WebSocketDisconnect, OSError):
                    pass
                finally:
                    workers.cancel_scope.cancel()

            workers.start_soon(send_snapshots)
            while (await socket.receive())["type"] != "websocket.disconnect":
                pass
            workers.cancel_scope.cancel()

    return router
