"""One bounded pool for TeleBot updates and short blocking calls from aiogram."""

import asyncio
import queue
import threading
import traceback
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from app.blocking import SaturatedError
from modules import log
from modules.database import db

logger = log.Logger()


@dataclass(eq=False)
class _Job:
    call: Callable
    result: asyncio.Future
    queued_at: float
    timer: asyncio.TimerHandle | None = None


class SyncExecutor:
    """Only the event loop owns admission, the FIFO and completion bookkeeping.

    Worker threads receive only dispatched jobs. Cancelling a caller can remove
    a queued job but cannot free a running thread or retry its side effects.
    """

    def __init__(
        self,
        *,
        workers: int = 2,
        queue_size: int = 16,
        queue_timeout: float = 5.0,
        admission_limit: int = 16,
    ):
        self.workers = workers
        self.queue_size = queue_size
        self.queue_timeout = queue_timeout
        self.admission_limit = admission_limit
        self._admitting = 0
        self._available = asyncio.Event()
        self._waiting: deque[_Job] = deque()
        self._running: set[_Job] = set()
        self._jobs: queue.Queue = queue.Queue()
        self._accepting = False
        self._stopped = False

    def start(self):
        if self._accepting or self._stopped:
            raise RuntimeError("Sync executor can only be started once")
        for index in range(self.workers):
            threading.Thread(target=self._worker, name=f"sync-worker-{index}", daemon=True).start()
        self._accepting = True

    @property
    def in_flight(self) -> int:
        return len(self._running) + len(self._waiting)

    def close(self):
        self._accepting = False
        self._available.set()

    async def shutdown(self, timeout: float = 8.0) -> int:
        self.close()
        pending = [job.result for job in (*self._running, *self._waiting)]
        if pending:
            await asyncio.wait(pending, timeout=timeout)
        self._stopped = True
        unfinished = self.in_flight
        while self._waiting:
            self._cancel_queued(self._waiting[0])
        for _ in range(self.workers):
            self._jobs.put(None)
        if unfinished:
            logger.log_error(f"Sync executor shut down with {unfinished} unfinished job(s).")
        return unfinished

    async def submit_background(self, func, *args, timeout: float) -> bool:
        """Legacy handlers reply on their worker. Bound even the wait for admission."""
        if self._accepting and self.in_flight >= self.workers + self.queue_size:
            if self._admitting >= self.admission_limit:
                raise SaturatedError
            self._admitting += 1
            try:
                async with asyncio.timeout(timeout):
                    while self._accepting and self.in_flight >= self.workers + self.queue_size:
                        self._available.clear()
                        await self._available.wait()
            except TimeoutError as exc:
                raise SaturatedError from exc
            finally:
                self._admitting -= 1
        if not self._accepting:
            return False
        job = self._enqueue(partial(func, *args))
        job.result.add_done_callback(self._log_unhandled)
        return True

    @staticmethod
    def _log_unhandled(result):
        if not result.cancelled() and (error := result.exception()) is not None:
            logger.log_error(f"Sync job raised:\n{''.join(traceback.format_exception(error))}")

    async def run(self, func, *args):
        """Short calls reject overflow immediately; only the wait for a worker expires."""
        if not self._accepting or self.in_flight >= self.workers + self.queue_size:
            raise SaturatedError
        job = self._enqueue(partial(func, *args))
        if job in self._waiting:
            job.timer = asyncio.get_running_loop().call_later(self.queue_timeout, self._expire, job)
        try:
            return await asyncio.shield(job.result)
        except asyncio.CancelledError:
            if job in self._waiting:
                self._cancel_queued(job)
            else:
                # The caller has left. Still retrieve any later worker exception.
                job.result.add_done_callback(self._log_unhandled)
            raise

    def _enqueue(self, call):
        loop = asyncio.get_running_loop()
        job = _Job(call, loop.create_future(), loop.time())
        self._waiting.append(job)
        self._dispatch()
        return job

    def _expire(self, job):
        self._waiting.remove(job)
        job.result.set_exception(SaturatedError())
        self._available.set()

    def _cancel_queued(self, job):
        self._waiting.remove(job)
        if job.timer:
            job.timer.cancel()
        job.result.cancel()
        self._available.set()

    def _dispatch(self):
        while self._waiting and len(self._running) < self.workers:
            job = self._waiting[0]
            if job.timer:
                job.timer.cancel()
                if asyncio.get_running_loop().time() - job.queued_at >= self.queue_timeout:
                    self._expire(job)
                    continue
            self._waiting.popleft()
            self._running.add(job)
            self._jobs.put((asyncio.get_running_loop(), job))

    def _finish(self, job, value, error):
        self._running.remove(job)
        if error is None:
            job.result.set_result(value)
        else:
            job.result.set_exception(error)
        self._available.set()
        self._dispatch()

    def _worker(self):
        while (item := self._jobs.get()) is not None:
            loop, job = item
            value = error = None
            try:
                try:
                    value = job.call()
                finally:
                    if not db.is_closed():
                        db.close()
            except Exception as exc:
                error = exc
            try:
                loop.call_soon_threadsafe(self._finish, job, value, error)
            except RuntimeError:
                return  # Event loop already closed after the shutdown deadline.
