"""Bounded worker pool that runs legacy (synchronous) handlers off the event loop.

- At most `workers` updates run at once; at most `queue_size` more wait.
- When full, submit() waits up to `saturation_wait` seconds for a slot, then
  rejects the update and calls `on_rejected` (to tell the user we are busy).
- Workers are daemon threads so a stuck handler can never keep the process alive
  past shutdown(timeout).
"""

import asyncio
import queue
import threading
import traceback
from collections.abc import Awaitable, Callable
from typing import Any

from modules import log

logger = log.Logger()

_STOP = object()


class LegacyExecutor:
    def __init__(
        self,
        process: Callable[[Any], None],
        *,
        workers: int = 2,
        queue_size: int = 16,
        saturation_wait: float = 5.0,
        on_rejected: Callable[[Any], Awaitable[None]] | None = None,
    ):
        self._process = process
        self.workers = workers
        self.queue_size = queue_size
        self.saturation_wait = saturation_wait
        self._on_rejected = on_rejected

        self._slots = asyncio.Semaphore(workers + queue_size)
        self._jobs: queue.Queue = queue.Queue()
        self._threads: list[threading.Thread] = []
        self._pending: set[asyncio.Future] = set()
        self._accepting = False
        self._closed = threading.Event()

    # --- lifecycle ---

    def start(self):
        for index in range(self.workers):
            thread = threading.Thread(target=self._worker, name=f"legacy-worker-{index}", daemon=True)
            thread.start()
            self._threads.append(thread)
        self._accepting = True

    async def shutdown(self, timeout: float = 8.0) -> int:
        """Stop accepting, wait up to `timeout` for accepted updates, return how many did not finish."""
        self._accepting = False
        unfinished = 0
        if self._pending:
            _, not_done = await asyncio.wait(set(self._pending), timeout=timeout)
            unfinished = len(not_done)
        self._closed.set()
        for _ in self._threads:
            self._jobs.put(_STOP)
        if unfinished:
            logger.log_error(f"Legacy executor shut down with {unfinished} unfinished update(s).")
        else:
            logger.log_info("Legacy executor shut down cleanly.")
        return unfinished

    # --- submission ---

    @property
    def in_flight(self) -> int:
        return len(self._pending)

    async def submit(self, update) -> bool:
        """Queue an update. Returns False when it was rejected (shutting down or saturated)."""
        if not self._accepting:
            logger.log_error("Legacy executor is not accepting updates; dropped one.")
            return False
        try:
            await asyncio.wait_for(self._slots.acquire(), self.saturation_wait)
        except TimeoutError:
            logger.log_error(
                f"Legacy executor saturated ({self.workers} running + {self.queue_size} queued); rejected one update."
            )
            await self._notify_rejected(update)
            return False

        if not self._accepting:
            # Shutdown started while waiting for a slot; the workers are already stopping.
            self._slots.release()
            logger.log_error("Legacy executor is not accepting updates; dropped one.")
            return False

        loop = asyncio.get_running_loop()
        future = loop.create_future()
        self._pending.add(future)
        future.add_done_callback(self._release)
        self._jobs.put((update, future, loop))
        return True

    def _release(self, future: asyncio.Future):
        self._pending.discard(future)
        self._slots.release()

    async def _notify_rejected(self, update):
        if self._on_rejected is None:
            return
        try:
            await self._on_rejected(update)
        except Exception:
            logger.log_error(f"Failed to notify rejected update:\n{traceback.format_exc()}")

    # --- worker threads ---

    def _worker(self):
        while True:
            job = self._jobs.get()
            if job is _STOP:
                return
            update, future, loop = job
            if not self._closed.is_set():
                try:
                    self._process(update)
                except Exception:
                    logger.log_error(f"Legacy handler raised:\n{traceback.format_exc()}")
            try:
                loop.call_soon_threadsafe(_finish, future)
            except RuntimeError:
                # Event loop already closed (process is exiting).
                return


def _finish(future: asyncio.Future):
    if not future.done():
        future.set_result(None)
