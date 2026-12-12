"""Running slow synchronous calls (AI SDKs) without blocking the event loop."""

import asyncio
import threading


class SaturatedError(Exception):
    """Too many requests are already waiting."""


class WorkLimiter:
    """`async with limiter:` lets `running` blocks run at once and `waiting` more queue, then raises."""

    def __init__(self, running: int, waiting: int):
        self._slots = asyncio.Semaphore(running)
        self._capacity = running + waiting
        self._entered = 0

    async def __aenter__(self):
        if self._entered >= self._capacity:
            raise SaturatedError
        self._entered += 1
        try:
            await self._slots.acquire()
        except BaseException:
            self._entered -= 1
            raise

    async def __aexit__(self, *exc_info):
        self._slots.release()
        self._entered -= 1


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
