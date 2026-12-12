import asyncio
import threading

import pytest

from app.blocking import SaturatedError, WorkLimiter, run_in_daemon_thread

pytestmark = pytest.mark.asyncio


async def _hold(limiter, release, log, name):
    async with limiter:
        log.append(name)
        await release.wait()


async def test_limiter_runs_two_queues_then_rejects():
    limiter, release, log = WorkLimiter(running=2, waiting=1), asyncio.Event(), []
    tasks = [asyncio.create_task(_hold(limiter, release, log, name)) for name in "abc"]
    await asyncio.sleep(0.01)
    assert log == ["a", "b"]
    with pytest.raises(SaturatedError):
        await _hold(limiter, release, log, "d")

    release.set()
    await asyncio.gather(*tasks)
    assert log == ["a", "b", "c"]
    await _hold(limiter, release, log, "e")  # capacity is free again


async def test_limiter_frees_capacity_on_error_and_cancel():
    limiter, release, log = WorkLimiter(running=1, waiting=1), asyncio.Event(), []
    with pytest.raises(ValueError):
        async with limiter:
            raise ValueError
    running = asyncio.create_task(_hold(limiter, release, log, "running"))
    queued = asyncio.create_task(_hold(limiter, release, log, "queued"))
    await asyncio.sleep(0.01)
    queued.cancel()
    await asyncio.gather(queued, return_exceptions=True)
    replacement = asyncio.create_task(_hold(limiter, release, log, "replacement"))
    await asyncio.sleep(0.01)
    release.set()
    await asyncio.gather(running, replacement)
    assert log == ["running", "replacement"]


async def test_daemon_thread_returns_and_raises():
    def work(value):
        return value, threading.current_thread().daemon, threading.get_ident()

    value, daemon, ident = await run_in_daemon_thread(work, 7)
    assert (value, daemon) == (7, True)
    assert ident != threading.get_ident()

    def fail():
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        await run_in_daemon_thread(fail)


async def test_late_result_after_cancel_is_ignored():
    release = threading.Event()
    task = asyncio.create_task(run_in_daemon_thread(release.wait, 5))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    errors = []
    asyncio.get_running_loop().set_exception_handler(lambda _, context: errors.append(context))
    release.set()
    await asyncio.sleep(0.05)
    assert errors == []
