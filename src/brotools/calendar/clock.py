"""Time as the platform sees it (M0-T4).

Modules ask a ``Clock`` for the time and use it to wait, in place of calling
``datetime.now`` or ``asyncio.sleep``. The simulator (M3) can then supply
simulated time without changes elsewhere.
"""

import asyncio
from abc import ABC, abstractmethod
from datetime import UTC, datetime


class Clock(ABC):
    @abstractmethod
    def now(self) -> datetime:
        """The current time in UTC, with its time zone."""

    @abstractmethod
    async def sleep_until(self, moment: datetime) -> None:
        """Wait until ``moment``. Returns at once if it has passed."""


class RealClock(Clock):
    # Longest single wait. The time is checked again afterwards, so a computer
    # that was asleep or had its clock corrected is noticed.
    MAX_WAIT_SECONDS = 1.0

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep_until(self, moment: datetime) -> None:
        if moment.utcoffset() is None:
            raise ValueError("the time needs a time zone")
        while (remaining := (moment - self.now()).total_seconds()) > 0:
            await asyncio.sleep(min(remaining, self.MAX_WAIT_SECONDS))


class SimulatedClock(Clock):
    """A UTC clock advanced by its replay on the same event loop."""

    def __init__(self, start: datetime):
        self._now = self._utc(start)
        self._change = asyncio.Event()
        self._closed = False

    @staticmethod
    def _utc(moment: datetime) -> datetime:
        if moment.utcoffset() is None:
            raise ValueError("the time needs a time zone")
        return moment.astimezone(UTC)

    def now(self) -> datetime:
        return self._now

    def advance_to(self, moment: datetime) -> None:
        moment = self._utc(moment)
        if self._closed or moment < self._now:
            raise ValueError("a closed clock or a past time cannot be advanced to")
        self._now = moment
        self._change.set()
        self._change = asyncio.Event()

    async def sleep_until(self, moment: datetime) -> None:
        moment = self._utc(moment)
        while self._now < moment:
            if self._closed:
                raise asyncio.CancelledError
            await self._change.wait()

    def close(self) -> None:
        self._closed = True
        self._change.set()
