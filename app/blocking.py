"""Admission for long async tasks and the temporary synchronous AI bridge."""

import asyncio
import threading
from collections import deque
from contextlib import asynccontextmanager


class SaturatedError(Exception):
    """No capacity or a request expired before it could start."""


class WorkLimiter:
    """One loop owns the long-task budget. AI has a ceiling, not reserved slots."""

    def __init__(self, running: int, waiting: int, *, ai_limit: int = 2, wait_timeout: float = 10.0):
        self._limit = running
        self._ai_limit = ai_limit
        self._waiting_limit = waiting
        self._wait_timeout = wait_timeout
        self._running = 0
        self._sessions: set[tuple[int, int]] = set()
        self._waiting: deque = deque()
        self._closed = False

    def close(self):
        self._closed = True
        while self._waiting:
            _, ready, _ = self._waiting.popleft()
            ready.cancel()

    @asynccontextmanager
    async def general(self):
        """Other long I/O can use all free capacity. Fast commands bypass this."""
        if self._closed or self._running >= self._limit:
            raise SaturatedError
        self._running += 1
        try:
            yield
        finally:
            self._running -= 1
            self._dispatch()

    @asynccontextmanager
    async def ask(self, session: tuple[int, int]):
        if self._closed or any(key == session for key, _, _ in self._waiting):
            raise SaturatedError
        if not self._can_start(session):
            if len(self._waiting) >= self._waiting_limit:
                raise SaturatedError
            loop = asyncio.get_running_loop()
            ready = loop.create_future()
            deadline = loop.time() + self._wait_timeout
            entry = (session, ready, deadline)
            self._waiting.append(entry)
            try:
                async with asyncio.timeout_at(deadline):
                    await ready
            except (TimeoutError, asyncio.CancelledError) as exc:
                # Dispatch may have reserved capacity just before cancellation.
                if entry not in self._waiting and not ready.cancelled():
                    self._release(session)
                if isinstance(exc, TimeoutError):
                    raise SaturatedError from exc
                raise
            finally:
                if entry in self._waiting:
                    self._waiting.remove(entry)
            if self._closed:
                self._release(session)
                raise asyncio.CancelledError
        else:
            self._reserve(session)
        try:
            yield
        finally:
            self._release(session)

    def _can_start(self, session):
        return self._running < self._limit and len(self._sessions) < self._ai_limit and session not in self._sessions

    def _reserve(self, session):
        self._sessions.add(session)
        self._running += 1

    def _release(self, session):
        self._sessions.remove(session)
        self._running -= 1
        self._dispatch()

    def _dispatch(self):
        for entry in tuple(self._waiting):
            session, ready, deadline = entry
            if ready.done() or asyncio.get_running_loop().time() >= deadline:
                continue
            if self._can_start(session):
                self._waiting.remove(entry)
                self._reserve(session)
                ready.set_result(None)


async def run_in_daemon_thread(func, *args):
    """Like asyncio.to_thread, but an unfinished call does not hold up process exit.

    Starts one thread per call, so callers must bound concurrency (WorkLimiter).
    """
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def finish(setter, value):
        if not future.done():
            setter(value)

    def target():
        try:
            outcome = (future.set_result, func(*args))
        except Exception as e:
            outcome = (future.set_exception, e)
        try:
            loop.call_soon_threadsafe(finish, *outcome)
        except RuntimeError:
            pass  # Event loop already closed (process is exiting).

    threading.Thread(target=target, name="blocking-call", daemon=True).start()
    return await future
