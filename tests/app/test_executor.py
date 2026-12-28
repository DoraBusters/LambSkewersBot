import asyncio
import threading

import pytest

from app.blocking import SaturatedError
from app.legacy.executor import LegacyExecutor

pytestmark = pytest.mark.asyncio


class BlockingProcess:
    """Legacy handler stand-in: records calls and blocks until released."""

    def __init__(self, block: bool = True):
        self.release = threading.Event()
        if not block:
            self.release.set()
        self.started: list[tuple[object, str]] = []
        self.finished: list[object] = []
        self._lock = threading.Lock()

    def __call__(self, update):
        with self._lock:
            self.started.append((update, threading.current_thread().name))
        self.release.wait(10)
        if update == "boom":
            raise ValueError("handler failed")
        with self._lock:
            self.finished.append(update)


async def _until(predicate, timeout=5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


def _executor(process, **kwargs):
    executor = LegacyExecutor(process, **kwargs)
    executor.start()
    return executor


async def test_runs_handler_in_worker_thread_off_the_loop():
    process = BlockingProcess(block=False)
    executor = _executor(process)

    assert await executor.submit("u1")
    await _until(lambda: process.finished == ["u1"])

    assert process.started[0][1].startswith("sync-worker-")
    assert process.started[0][1] != threading.current_thread().name
    await executor.shutdown(1)


async def test_submit_does_not_block_the_event_loop():
    process = BlockingProcess()
    executor = _executor(process)
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.01)

    task = asyncio.create_task(ticker())
    for index in range(4):
        assert await executor.submit(index)
    await asyncio.sleep(0.2)
    task.cancel()

    assert ticks > 5
    process.release.set()
    await executor.shutdown(2)


async def test_at_most_workers_run_concurrently():
    process = BlockingProcess()
    executor = _executor(process, workers=2, queue_size=4)

    for index in range(5):
        assert await executor.submit(index)
    await _until(lambda: len(process.started) == 2)
    await asyncio.sleep(0.1)

    assert len(process.started) == 2
    assert executor.in_flight == 5
    process.release.set()
    await _until(lambda: len(process.finished) == 5)
    assert sorted(process.finished) == [0, 1, 2, 3, 4]
    await executor.shutdown(1)


async def test_saturated_submit_waits_then_rejects_and_notifies():
    process = BlockingProcess()
    rejected = []

    async def on_rejected(update):
        rejected.append(update)

    executor = _executor(process, workers=1, queue_size=1, saturation_wait=0.2, on_rejected=on_rejected)
    assert await executor.submit("a")
    assert await executor.submit("b")

    started = asyncio.get_running_loop().time()
    assert not await executor.submit("c")
    waited = asyncio.get_running_loop().time() - started

    assert rejected == ["c"]
    assert 0.15 <= waited < 1.0
    process.release.set()
    await _until(lambda: sorted(process.finished) == ["a", "b"])
    await executor.shutdown(1)


async def test_slot_freed_while_waiting_lets_update_in():
    process = BlockingProcess()
    executor = _executor(process, workers=1, queue_size=0, saturation_wait=2.0)
    assert await executor.submit("a")

    asyncio.get_running_loop().call_later(0.2, process.release.set)
    assert await executor.submit("b")

    await _until(lambda: process.finished == ["a", "b"])
    await executor.shutdown(1)


async def test_handler_exception_is_logged_and_slot_released():
    process = BlockingProcess(block=False)
    executor = _executor(process, workers=1, queue_size=0, saturation_wait=1.0)

    assert await executor.submit("boom")
    assert await executor.submit("after")

    await _until(lambda: process.finished == ["after"])
    assert executor.in_flight == 0
    await executor.shutdown(1)


async def test_rejection_notifier_failure_does_not_propagate():
    process = BlockingProcess()

    async def failing_notifier(update):
        raise RuntimeError("telegram down")

    executor = _executor(process, workers=1, queue_size=0, saturation_wait=0.05, on_rejected=failing_notifier)
    assert await executor.submit("a")
    assert not await executor.submit("b")
    process.release.set()
    await executor.shutdown(1)


async def test_shutdown_waits_for_in_flight_updates():
    process = BlockingProcess()
    executor = _executor(process)
    assert await executor.submit("a")
    await _until(lambda: len(process.started) == 1)

    asyncio.get_running_loop().call_later(0.2, process.release.set)
    unfinished = await executor.shutdown(5)

    assert unfinished == 0
    assert process.finished == ["a"]


async def test_shutdown_gives_up_after_timeout():
    process = BlockingProcess()
    executor = _executor(process, workers=2, queue_size=4)
    for index in range(3):
        assert await executor.submit(index)
    await _until(lambda: len(process.started) == 2)

    started = asyncio.get_running_loop().time()
    unfinished = await executor.shutdown(0.3)
    elapsed = asyncio.get_running_loop().time() - started

    assert unfinished == 3
    assert elapsed < 1.0
    process.release.set()
    await asyncio.sleep(0.2)
    # The queued update is not started after shutdown.
    assert len(process.started) == 2


async def test_submit_after_shutdown_is_refused():
    process = BlockingProcess(block=False)
    executor = _executor(process)
    await executor.shutdown(1)

    assert not await executor.submit("late")
    assert process.started == []


async def test_update_waiting_for_a_slot_is_dropped_when_shutdown_starts():
    process = BlockingProcess()
    executor = _executor(process, workers=1, queue_size=0, saturation_wait=5)
    assert await executor.submit("a")
    waiting = asyncio.create_task(executor.submit("b"))
    await asyncio.sleep(0.05)

    shutdown = asyncio.create_task(executor.shutdown(2))
    await asyncio.sleep(0.05)
    process.release.set()

    assert await shutdown == 0
    assert await waiting is False
    assert process.finished == ["a"]


async def test_submit_before_start_is_refused():
    process = BlockingProcess(block=False)
    executor = LegacyExecutor(process)

    assert not await executor.submit("early")


async def test_mixed_jobs_share_fifo_and_capacity():
    process = BlockingProcess()
    executor = _executor(process, workers=1, queue_size=2)
    assert await executor.submit("legacy")
    await _until(lambda: len(process.started) == 1)
    calls = [asyncio.create_task(executor.run(process, name)) for name in ("calc", "db")]
    await _until(lambda: executor.in_flight == 3)
    with pytest.raises(SaturatedError):
        await executor.run(process, "overflow")
    process.release.set()
    await asyncio.gather(*calls)
    assert process.finished == ["legacy", "calc", "db"]
    assert len({thread for _, thread in process.started}) == 1
    assert await executor.shutdown() == 0


async def test_expired_or_cancelled_queue_entries_never_run():
    process = BlockingProcess()
    executor = _executor(process, workers=1, queue_size=1, queue_timeout=0.05)
    assert await executor.submit("legacy")
    with pytest.raises(SaturatedError):
        await executor.run(process, "expired")
    task = asyncio.create_task(executor.run(process, "cancelled"))
    await _until(lambda: executor.in_flight == 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    process.release.set()
    assert await executor.shutdown() == 0
    assert process.finished == ["legacy"]


async def test_cancelling_caller_does_not_release_running_worker():
    process = BlockingProcess()
    executor = _executor(process, workers=1, queue_size=0)
    task = asyncio.create_task(executor.run(process, "write"))
    await _until(lambda: len(process.started) == 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(SaturatedError):
        await executor.run(process, "duplicate")
    process.release.set()
    assert await executor.shutdown() == 0
    assert process.finished == ["write"]


async def test_db_job_closes_connection_even_after_failure():
    from modules.database import AllowedChat, db

    def failing_write():
        with db.atomic():
            AllowedChat.create(chat_id=101)
            raise ValueError("rollback")

    executor = _executor(BlockingProcess(), workers=1)
    with pytest.raises(ValueError, match="rollback"):
        await executor.run(failing_write)
    assert await executor.run(db.is_closed)
    assert await executor.run(AllowedChat.select().count) == 0
    assert await executor.run(db.is_closed)
    assert await executor.shutdown() == 0
