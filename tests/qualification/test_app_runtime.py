"""Qualification scenarios specific to the aiogram entry point (QT-01, 02, 06, 07)."""

import asyncio
import multiprocessing
import os
import signal
import sys
import threading
import time

import pytest

import app.main as app_main
from resources import strings
from tests.qualification.client import FakeChat, FakeUser, MockClient

pytestmark = pytest.mark.qualification


def _block_clear_chat(driver, release: threading.Event, started: list):
    """Make /clear_chat block in the legacy worker until `release` is set."""

    def blocking_clear_chat(message):
        started.append(threading.current_thread().name)
        release.wait(30)
        # A worker abandoned by shutdown outlives its test; its sends would reach the next test's stub.
        if driver.app.unfinished_on_shutdown is None:
            driver.hub.bot.send_message(message.chat.id, "done")

    driver.hub.clear_chat_handler = blocking_clear_chat


def test_pending_updates_before_start_are_all_dropped(app_bot, stub_server):
    """QT-01 (D-10): unlike the legacy bot, no update queued while down is handled."""
    for user_id in (1, 2, 3):
        MockClient(stub_server, FakeUser(id=user_id), FakeChat(id=user_id)).send_text("/ping")

    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    stub_server.wait_idle()

    assert stub_server.calls_to("deleteWebhook")[0].params["drop_pending_updates"] == "true"
    assert stub_server.calls_to("sendMessage") == []


def test_startup_continues_when_command_registration_fails(app_bot, stub_server, client):
    """QT-02."""
    stub_server.fail_next("setMyCommands", status=500)
    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    client.send_text("/ping")

    sent = stub_server.wait_for_method("sendMessage")
    assert sent[0].params["text"] == strings.working_msg


def test_startup_registers_same_commands_as_legacy(app_bot, stub_server):
    app_bot.start()
    commands = stub_server.wait_for_method("setMyCommands")[0].params["commands"]
    assert [(c["command"], c["description"]) for c in commands] == list(strings.bot_command_descriptions.items())


def test_saturated_legacy_queue_rejects_with_busy_message(monkeypatch, app_bot, stub_server, client):
    """QT-06: 2 running + 16 queued are accepted; the next one waits, then gets the busy reply."""
    monkeypatch.setattr(app_main, "LEGACY_SATURATION_WAIT", 0.5)
    release, started = threading.Event(), []
    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    _block_clear_chat(app_bot, release, started)

    capacity = app_main.SYNC_WORKERS + app_main.SYNC_QUEUE_SIZE
    try:
        for _ in range(capacity + 1):
            client.send_text("/clear_chat")
        busy = stub_server.wait_for(
            lambda calls: any(c.params.get("text") == strings.busy_msg for c in calls), timeout=10
        )
        assert len(started) == app_main.SYNC_WORKERS  # only two ran concurrently
    finally:
        release.set()

    done = stub_server.wait_for(
        lambda calls: sum(c.params.get("text") == "done" for c in calls) >= capacity, timeout=15
    )
    busy_replies = [c for c in done if c.params.get("text") == strings.busy_msg]
    assert len(busy_replies) == 1
    assert "reply_parameters" in busy_replies[0].params
    assert sum(c.params.get("text") == "done" for c in done) == capacity
    assert len(busy) >= 1


def test_saturated_callback_gets_alert(monkeypatch, app_bot, stub_server, client):
    monkeypatch.setattr(app_main, "LEGACY_SATURATION_WAIT", 0.3)
    monkeypatch.setattr(app_main, "SYNC_QUEUE_SIZE", 0)
    release, started = threading.Event(), []
    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    _block_clear_chat(app_bot, release, started)
    try:
        client.send_text("/clear_chat")
        client.send_text("/clear_chat")
        stub_server.wait_for(lambda calls: len(started) == 2, timeout=5)
        client.press_button("laftel_menu:portal", client.bot_message(strings.start_msg))
        alert = stub_server.wait_for(
            lambda calls: any(c.method == "answerCallbackQuery" and c.params.get("show_alert") for c in calls),
            timeout=5,
        )
    finally:
        release.set()
    call = next(c for c in alert if c.method == "answerCallbackQuery")
    assert call.params["text"] == strings.busy_msg
    assert call.params["show_alert"] == "true"


def test_shutdown_waits_for_in_flight_then_gives_up(monkeypatch, app_bot, stub_server, client):
    """QT-07: stop() returns within the shutdown timeout even if handlers are stuck."""
    monkeypatch.setattr(app_main, "SHUTDOWN_TIMEOUT", 1.0)
    release, started = threading.Event(), []
    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    _block_clear_chat(app_bot, release, started)
    try:
        for _ in range(3):
            client.send_text("/clear_chat")
        stub_server.wait_for(lambda calls: len(started) == 2, timeout=5)
        stub_server.wait_idle(quiet=0.2)

        elapsed = app_bot.stop()
    finally:
        release.set()

    assert elapsed < 5
    assert app_bot.app.unfinished_on_shutdown == 3


def test_shutdown_lets_short_handlers_finish(monkeypatch, app_bot, stub_server, client):
    monkeypatch.setattr(app_main, "SHUTDOWN_TIMEOUT", 5.0)
    release, started = threading.Event(), []
    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    _block_clear_chat(app_bot, release, started)

    client.send_text("/clear_chat")
    stub_server.wait_for(lambda calls: len(started) == 1, timeout=5)
    threading.Timer(0.5, release.set).start()
    app_bot.stop()

    assert app_bot.app.unfinished_on_shutdown == 0
    assert [c.params["text"] for c in stub_server.calls_to("sendMessage")] == ["done"]


def test_ping_is_answered_by_aiogram_even_when_legacy_is_saturated(monkeypatch, app_bot, stub_server, client):
    """/ping runs on the migrated path: it does not wait behind blocked legacy workers."""
    monkeypatch.setattr(app_main, "SYNC_QUEUE_SIZE", 0)
    release, started = threading.Event(), []
    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    _block_clear_chat(app_bot, release, started)
    try:
        client.send_text("/clear_chat")
        client.send_text("/clear_chat")
        stub_server.wait_for(lambda calls: len(started) == 2, timeout=5)
        client.send_text("/ping")
        sent = stub_server.wait_for(
            lambda calls: any(c.params.get("text") == strings.working_msg for c in calls), timeout=3
        )
        assert not any(c.params.get("text") == "done" for c in sent)
    finally:
        release.set()


def test_ping_for_another_bot_is_ignored(app_bot, stub_server, client):
    """D-18: the legacy bot answered '/ping@other_bot'; the aiogram one does not."""
    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    client.send_text("/ping@other_bot")
    client.send_text("/ping@stub_test_bot")
    stub_server.wait_idle()

    assert [c.params["text"] for c in stub_server.calls_to("sendMessage")] == [strings.working_msg]


def test_requests_every_update_type_the_bot_handles(app_bot, stub_server):
    """Telegram only delivers requested types; buttons must arrive even without an aiogram callback handler."""
    app_bot.start()
    polled = stub_server.wait_for_method("getUpdates")
    assert polled[0].params["allowed_updates"] == ["message", "callback_query"]


def test_shutdown_waits_for_migrated_handlers(monkeypatch, app_bot, stub_server, client):
    """A migrated reply in progress is sent before the bot session is closed."""
    started = threading.Event()
    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    real_call = type(app_bot.app.bot).__call__

    async def slow_call(self, method, request_timeout=None):
        if type(method).__name__ == "SendMessage":
            started.set()
            await asyncio.sleep(0.5)
        return await real_call(self, method, request_timeout)

    monkeypatch.setattr(type(app_bot.app.bot), "__call__", slow_call)
    client.send_text("/ping")
    assert started.wait(5)
    app_bot.stop()

    assert app_bot.app.unfinished_on_shutdown == 0
    assert [c.params["text"] for c in stub_server.calls_to("sendMessage")] == [strings.working_msg]


def _allow_slow_ask(driver, client, delay):
    driver.hub.ai_chat.allow_chat(client.chat.id)
    driver.hub.ai_chat.provider.delay = delay


def test_slow_asks_do_not_delay_other_commands(app_bot, stub_server, client):
    """QT-09: two AI calls in progress used to occupy both legacy workers."""
    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    _allow_slow_ask(app_bot, client, 3)
    other = MockClient(stub_server, FakeUser(id=123))
    app_bot.hub.ai_chat.allow_chat(other.chat.id)
    client.send_text("/ask 하나")
    other.send_text("/ask 둘")
    stub_server.wait_for(
        lambda calls: sum(c.params.get("text") == strings.ask_waiting_msg for c in calls) == 2, timeout=3
    )
    client.send_text("/ask 셋")  # waits for a slot
    client.send_text("/ping")
    client.send_text("/clear_chat")  # legacy side

    calls = stub_server.wait_for(
        lambda calls: {strings.working_msg, strings.ask_clear_msg} <= {c.params.get("text") for c in calls}, timeout=2
    )
    texts = [c.params.get("text") for c in calls]
    assert texts.count(strings.ask_waiting_msg) == 2
    assert not any("stub answer" in (text or "") for text in texts)
    stub_server.wait_for(
        lambda calls: sum("stub answer" in (c.params.get("text") or "") for c in calls) == 3, timeout=10
    )


def test_shutdown_removes_waiting_message_of_unfinished_ask(monkeypatch, app_bot, stub_server, client):
    monkeypatch.setattr(app_main, "SHUTDOWN_TIMEOUT", 0.5)
    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    _allow_slow_ask(app_bot, client, 6)
    client.send_text("/ask 오래 걸리는 질문")
    stub_server.wait_for_method("sendMessage")

    elapsed = app_bot.stop()

    assert elapsed < 3
    assert app_bot.app.unfinished_on_shutdown == 1
    (waiting,) = stub_server.calls_to("sendMessage")
    (deleted,) = stub_server.calls_to("deleteMessage")
    assert int(deleted.params["message_id"]) == waiting.result["message_id"]


def test_both_groups_saturated_still_answer_fast_commands(monkeypatch, app_bot, stub_server, client):
    """QT-10: hold two AI calls before blocking the workers needed for their DB checks."""
    monkeypatch.setattr(app_main, "SYNC_QUEUE_SIZE", 0)
    app_bot.start()
    stub_server.wait_for_method("getUpdates")
    other = MockClient(stub_server, FakeUser(id=123))
    third = MockClient(stub_server, FakeUser(id=456))
    provider = app_bot.hub.ai_chat.provider
    original = provider.ask
    ai_started = threading.Barrier(3)
    release, started = threading.Event(), []

    def slow(*args):
        ai_started.wait(timeout=5)
        return original(*args)

    monkeypatch.setattr(provider, "ask", slow)
    for user in (client, other):
        _allow_slow_ask(app_bot, user, 30)
        user.send_text("/ask 질문")
    ai_started.wait(timeout=5)
    _block_clear_chat(app_bot, release, started)
    try:
        for _ in range(2):
            third.send_text("/clear_chat")
        stub_server.wait_for(lambda _: len(started) == 2, timeout=5)
        third.send_text("/calc 1+1")
        third.send_text("/shoot")
        stub_server.wait_for(lambda calls: sum(c.params.get("text") == strings.busy_msg for c in calls) == 2)
        for _ in range(5):
            third.send_text("/ping")
            third.send_text("/help")
        expected = (strings.working_msg, strings.start_msg)
        calls = stub_server.wait_for(
            lambda records: all(sum(c.params.get("text") == text for c in records) == 5 for text in expected),
            timeout=2,
        )
        assert not any("stub answer" in (c.params.get("text") or "") for c in calls)
    finally:
        release.set()
    stub_server.wait_for(
        lambda calls: sum("stub answer" in (c.params.get("text") or "") for c in calls) == 2, timeout=35
    )


def _signal_target(url, chat_id, ai_started, sync_started):
    """Spawned with a temporary working directory and a loopback-only bot endpoint."""
    from modules.ai import chat
    from modules.database import init_db
    from tests.qualification.conftest import FakeAIProvider
    from tests.qualification.stub_telegram import TOKEN

    class SlowProvider(FakeAIProvider):
        def ask(self, *args):
            ai_started.set()
            time.sleep(30)
            return "late"

    def slow_handler(message):
        sync_started.set()
        time.sleep(30)

    chat.GeminiProvider = chat.OpenAIProvider = SlowProvider
    init_db()
    app = app_main.BotApp(TOKEN, url).build()
    app.legacy.hub.ai_chat.allow_chat(chat_id)
    app.legacy.hub.clear_chat_handler = slow_handler
    asyncio.run(app.run())
    assert app.unfinished_on_shutdown == 2


@pytest.mark.skipif(sys.platform == "win32", reason="requires POSIX SIGTERM")
def test_sigterm_shares_one_deadline_across_groups(stub_server, client):
    ctx = multiprocessing.get_context("spawn")
    ai_started, sync_started = ctx.Event(), ctx.Event()
    process = ctx.Process(target=_signal_target, args=(stub_server.base_url, client.chat.id, ai_started, sync_started))
    process.start()
    try:
        stub_server.wait_for_method("getUpdates", timeout=90)
        client.send_text("/ask first")
        assert ai_started.wait(5)
        client.send_text("/ask queued")
        client.send_text("/clear_chat")
        assert sync_started.wait(5)
        stub_server.wait_idle(quiet=0.2)
        started = time.monotonic()
        os.kill(process.pid, signal.SIGTERM)
        process.join(timeout=10)
        assert process.exitcode == 0
        assert time.monotonic() - started < 10
        assert len(stub_server.calls_to("sendMessage")) == 1
        assert len(stub_server.calls_to("deleteMessage")) == 1
    finally:
        if process.is_alive():
            process.kill()
            process.join(timeout=5)
