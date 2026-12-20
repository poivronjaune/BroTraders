"""Run an on-demand scan independently of the requesting browser."""

import asyncio
import logging

from ..calendar import Clock
from .history import RunInput, RunStatus, SavedRun, ScanConflict, ScanStore
from .models import ScanOutcome
from .service import WatchlistScanner

log = logging.getLogger(__name__)


class ScanRuns:
    def __init__(self, store: ScanStore, clock: Clock, scanner: WatchlistScanner | None):
        self._store = store
        self._clock = clock
        self._scanner = scanner
        self._task: asyncio.Task | None = None
        self._recovered = scanner is None

    @property
    def store(self) -> ScanStore:
        if not self._recovered:
            self._store.recover_interrupted(self._clock.now())
            self._recovered = True
        return self._store

    def existing(self, request: RunInput) -> SavedRun | None:
        saved = self.store.run(request.run_id)
        if saved is not None and (saved.criteria != request.criteria or saved.label != request.label):
            raise ScanConflict("That scan request ID was already used with different criteria")
        return saved

    def start(self, request: RunInput) -> SavedRun:
        if self._scanner is None:
            raise ScanConflict("Fresh scans are unavailable in simulated mode")
        saved = self.store.claim(request, self._clock.now())
        self._task = asyncio.create_task(self._execute(saved, self._scanner))
        return saved

    async def _execute(self, run: SavedRun, scanner: WatchlistScanner) -> None:
        result = None
        error = None
        try:
            result = await scanner.run(run.criteria)
            unavailable = sum(row.outcome is ScanOutcome.UNAVAILABLE for row in result.candidates)
            if unavailable == len(result.candidates):
                status = RunStatus.UNAVAILABLE
            elif unavailable:
                status = RunStatus.PARTIAL
            else:
                status = RunStatus.COMPLETED
        except asyncio.CancelledError:
            status = RunStatus.FAILED
            error = "The backend stopped before the scan completed"
        except Exception:
            log.exception("Scan %s failed", run.run_id)
            status = RunStatus.FAILED
            error = "The backend could not complete this scan. See the backend log."
        try:
            self.store.finish(run.run_id, status, self._clock.now(), result=result, error=error)
        except Exception:
            log.exception("Could not save the completion of scan %s", run.run_id)
        finally:
            self._task = None

    async def shutdown(self) -> None:
        task = self._task
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            # Handles a task cancelled before its coroutine started, too.
            self.store.recover_interrupted(self._clock.now())
