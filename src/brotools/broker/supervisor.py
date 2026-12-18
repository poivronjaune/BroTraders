"""Keeps a broker connected until told to disconnect (M1-T1, plan D4)."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable

from .interface import Broker
from .models import ConnectionState, ConnectionStatus

log = logging.getLogger(__name__)


class ConnectionSupervisor:
    """``start`` connects and retries; ``stop`` disconnects and stops retrying."""

    def __init__(
        self,
        broker: Broker,
        retry_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._broker = broker
        self._retry_seconds = retry_seconds
        self._sleep = sleep
        self._task: asyncio.Task | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        """Begin in the background. Does nothing if already started."""
        if not self.running:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self._broker.disconnect()

    async def _run(self) -> None:
        changed = asyncio.Event()

        def on_event(event) -> None:
            if isinstance(event, ConnectionStatus):
                changed.set()

        unsubscribe = self._broker.subscribe(on_event)
        last_failure = None
        try:
            while True:
                changed.clear()
                if self._broker.status.state is ConnectionState.CONNECTED:
                    await changed.wait()
                    status = self._broker.status
                    if status.state is ConnectionState.CONNECTED:
                        if status.message:
                            log.warning("%s", status.message)
                        continue
                    log.warning("%s", status.message or "Disconnected from the broker")
                else:
                    try:
                        status = await self._broker.connect()
                    except Exception as error:
                        failure = str(error)
                        # Say each reason once, not at every attempt.
                        if failure != last_failure:
                            log.warning(
                                "%s. Retrying every %g seconds",
                                failure,
                                self._retry_seconds,
                            )
                            last_failure = failure
                    else:
                        log.info(
                            "Connected to %s account %s",
                            status.account_type.value,
                            status.account_id,
                        )
                        last_failure = None
                        continue
                await self._sleep(self._retry_seconds)
        finally:
            unsubscribe()
