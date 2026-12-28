import asyncio
import threading

import pytest

from app.blocking import SaturatedError, WorkLimiter, run_in_daemon_thread

pytestmark = pytest.mark.asyncio


async def test_ai_waiting_for_its_session_does_not_hold_shared_capacity():
    limiter, release, log = WorkLimiter(3, 16), asyncio.Event(), []
    async with limiter.ask((1, 65)):
        second = asyncio.create_task(_hold(limiter, release, log, "A2"))
        await asyncio.sleep(0)
        with pytest.raises(SaturatedError):
            async with limiter.ask((1, 65)):
                pytest.fail("third question must be rejected")
        async with limiter.ask((1, 66)), limiter.general():
            assert not log
            with pytest.raises(SaturatedError):
                async with limiter.general():
                    pytest.fail("group limit exceeded")
        assert not log
    release.set()
    await second
    assert log == ["A2"]
    async with limiter.general(), limiter.general(), limiter.general():
        pass


async def test_expiry_and_shutdown_never_start_queued_questions():
    limiter = WorkLimiter(3, 16, wait_timeout=0.03)
    async with limiter.ask((1, 65)):
        with pytest.raises(SaturatedError):
            async with limiter.ask((1, 65)):
                pytest.fail("expired request started")
        log = []
        waiting = asyncio.create_task(_hold(limiter, asyncio.Event(), log, "A2"))
        await asyncio.sleep(0)
        limiter.close()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert log == []


async def test_cancel_at_handoff_returns_reserved_capacity():
    limiter = WorkLimiter(1, 1)
    async with limiter.general():
        waiting = asyncio.create_task(_hold(limiter, asyncio.Event(), [], "A1"))
        await asyncio.sleep(0)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    async with limiter.general():
        pass


async def _hold(limiter, release, log, name):
    async with limiter.ask((1, ord(name[0]))):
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
        async with limiter.ask((1, 1)):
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
