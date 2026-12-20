"""Replay a pinned regular-session snapshot on simulated market time."""

import asyncio
import sqlite3
from bisect import bisect_left
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import uuid4

from ..calendar.clock import SimulatedClock
from ..calendar.sessions import EXCHANGE_CALENDARS, session_hours
from .historical import read_bars

MINUTE = timedelta(minutes=1)


@dataclass(frozen=True)
class ReplaySource:
    exchange: str
    ticker: str
    day: date
    opens_at: datetime
    closes_at: datetime
    bars: tuple[dict, ...]
    times: tuple[datetime, ...]


def load_replay(db: sqlite3.Connection, exchange: str, ticker: str, day: date) -> ReplaySource:
    if exchange not in EXCHANGE_CALENDARS:
        raise ValueError("This exchange group has no supported replay calendar.")
    hours = session_hours(exchange, day)
    if hours is None:
        raise ValueError("The chosen date has no regular trading session.")
    opens, closes = hours
    bars = tuple(read_bars(db, exchange, ticker, opens, closes))
    if not bars:
        raise ValueError("There are no regular-session bars for the chosen series and date.")
    return ReplaySource(exchange, ticker, day, opens, closes, bars, tuple(
        datetime.fromisoformat(bar["timestamp"]) for bar in bars
    ))


class ReplayConflict(ValueError):
    """The session or the requested control no longer matches the current state."""


class ReplayService:
    def __init__(self, wait: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self._wait = wait
        self._change = asyncio.Condition()
        self._source: ReplaySource | None = None
        self._clock: SimulatedClock | None = None
        self._player: asyncio.Task | None = None
        self._id = ""
        self._status = "paused"
        self._speed = 1.0
        self._sequence = 0
        self._closed = False

    @property
    def clock(self) -> SimulatedClock | None:
        return self._clock

    def _publish(self) -> None:
        self._sequence += 1
        self._change.notify_all()

    def _snapshot(self) -> dict | None:
        source, clock = self._source, self._clock
        if source is None or clock is None:
            return None
        now = clock.now()
        revealed = bisect_left(source.times, now)
        return {
            "session_id": self._id, "sequence": self._sequence, "status": self._status,
            "speed": self._speed, "exchange": source.exchange, "ticker": source.ticker, "day": source.day,
            "time": now, "opens_at": source.opens_at, "closes_at": source.closes_at,
            "source": "Local historical data",
            "expected_minutes": int((source.closes_at - source.opens_at) / MINUTE),
            "available_bars": len(source.bars),
            "last_minute_had_bar": None if now == source.opens_at else (
                revealed > 0 and source.times[revealed - 1] == now - MINUTE
            ),
            "bars": source.bars[:revealed],
        }

    async def state(self) -> dict | None:
        async with self._change:
            return self._snapshot()

    async def updates(self, after: int) -> tuple[int, dict | None]:
        async with self._change:
            await self._change.wait_for(lambda: self._closed or self._sequence > after)
            if self._closed:
                raise asyncio.CancelledError
            return self._sequence, self._snapshot()

    def _stop_player(self) -> asyncio.Task | None:
        player, self._player = self._player, None
        if player is not None:
            player.cancel()
        return player

    def _reset(self, source: ReplaySource) -> None:
        self._stop_player()
        if self._clock is not None:
            self._clock.close()
        self._source = source
        self._clock = SimulatedClock(source.opens_at)
        self._id = uuid4().hex
        self._status = "paused"

    async def open(self, source: ReplaySource) -> dict:
        async with self._change:
            if self._closed:
                raise ReplayConflict("Replay is shutting down.")
            self._speed = 1.0
            self._reset(source)
            self._publish()
            return self._snapshot()

    async def control(self, session_id: str, action: str, speed: float | None = None) -> dict:
        async with self._change:
            source = self._source
            if source is None or self._id != session_id:
                raise ReplayConflict("This replay is no longer current. Fetch the current state.")
            match action:
                case "play":
                    if self._status == "finished":
                        raise ReplayConflict("Restart the finished session before playing.")
                    if self._status != "playing":
                        self._status = "playing"
                        self._player = asyncio.create_task(self._play())
                case "pause":
                    if self._status == "playing":
                        self._stop_player()
                        self._status = "paused"
                case "step":
                    if self._status != "paused":
                        raise ReplayConflict("Step requires a paused session.")
                    self._advance()
                case "speed":
                    if speed is None or not 0.5 <= speed <= 600:
                        raise ValueError("Speed must be between 0.5 and 600.")
                    self._speed = speed
                    if self._status == "playing":
                        self._stop_player()
                        self._player = asyncio.create_task(self._play())
                case "restart":
                    self._reset(source)
                case _:
                    raise ValueError("Unknown replay control.")
            self._publish()
            return self._snapshot()

    def _advance(self) -> None:
        source, clock = self._source, self._clock
        assert source is not None and clock is not None
        clock.advance_to(clock.now() + MINUTE)
        if clock.now() == source.closes_at:
            self._status = "finished"
            clock.close()

    async def _play(self) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time()
        period = 60 / self._speed
        while True:
            deadline += period
            await self._wait(max(0, deadline - loop.time()))
            async with self._change:
                if self._player is not asyncio.current_task():
                    return
                self._advance()
                self._publish()
                if self._status == "finished":
                    self._player = None
                    return

    async def shutdown(self) -> None:
        async with self._change:
            self._closed = True
            player = self._stop_player()
            if self._clock is not None:
                self._clock.close()
            self._source = self._clock = None
            self._publish()
        if player is not None:
            await asyncio.gather(player, return_exceptions=True)
