"""Smoke scenarios proving the stub environment drives the current (pyTelegramBotAPI) bot.

These also pin down current behavior that the aiogram implementation must match or
consciously change.
"""

import pytest
import requests

from resources import strings
from tests.qualification.client import FakeChat, FakeUser, MockClient

pytestmark = pytest.mark.qualification


def test_ping_replies_with_working_message(legacy_bot, stub_server, client):
    legacy_bot.start()
    client.send_text("/ping")

    sent = stub_server.wait_for_method("sendMessage")
    assert sent[0].params["chat_id"] == str(client.chat.id)
    assert sent[0].params["text"] == strings.working_msg
    assert "reply_parameters" not in sent[0].params


def test_startup_registers_commands(legacy_bot, stub_server):
    legacy_bot.start()

    calls = stub_server.wait_for_method("setMyCommands")
    commands = calls[0].params["commands"]
    assert [command["command"] for command in commands] == list(strings.bot_command_descriptions)


def test_startup_continues_when_command_registration_fails(legacy_bot, stub_server, client):
    stub_server.fail_next("setMyCommands", status=500)
    legacy_bot.start()
    client.send_text("/ping")

    sent = stub_server.wait_for_method("sendMessage")
    assert sent[0].params["text"] == strings.working_msg


def test_pending_updates_before_start_keep_only_newest(legacy_bot, stub_server):
    """Current skip_pending (getUpdates offset=-1) forgets older updates but still handles the newest one."""
    first = MockClient(stub_server, FakeUser(id=1), FakeChat(id=1))
    second = MockClient(stub_server, FakeUser(id=2), FakeChat(id=2))
    third = MockClient(stub_server, FakeUser(id=3), FakeChat(id=3))
    first.send_text("/ping")
    second.send_text("/ping")
    third.send_text("/ping")

    legacy_bot.start()
    sent = stub_server.wait_for_method("sendMessage")
    # Give the bot a few more polling cycles to (incorrectly) handle the older ones.
    with pytest.raises(TimeoutError):
        stub_server.wait_for_method("sendMessage", count=2, timeout=1.5)
    assert [call.params["chat_id"] for call in sent] == ["3"]


def test_help_button_answers_callback_and_sends_help(legacy_bot, stub_server, client):
    legacy_bot.start()
    client.press_button("coin_toss")

    stub_server.wait_for_method("answerCallbackQuery")
    sent = stub_server.wait_for_method("sendMessage")
    assert sent[0].params["text"] == strings.coin_toss_help_msg


def test_external_network_is_blocked():
    with pytest.raises(requests.exceptions.ConnectionError):
        requests.get("https://example.com", timeout=2)
