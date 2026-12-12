from unittest.mock import AsyncMock, Mock

import pytest
from aiogram.client.default import Default
from aiogram.methods import AnswerCallbackQuery, SendChatAction, SendMessage

from app.routers import help
from bin.handlers import QUERY_STRINGS
from resources import strings
from tests.app.recording_bot import RecordingBot, feed
from tests.app.updates import callback_update, message_update


def test_help_map_matches_legacy():
    assert help.QUERY_STRINGS == QUERY_STRINGS


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["/start", "/help@stub_test_bot"])
async def test_help_menu(command):
    (sent,) = await feed(message_update(command))
    assert isinstance(sent, SendMessage)
    assert (sent.chat_id, sent.text) == (42, strings.start_msg)
    assert sent.reply_markup.model_dump(exclude_none=True) == strings.main_keyboard.to_dict()
    assert sent.reply_parameters is None
    assert sent.message_thread_id is None


@pytest.mark.asyncio
async def test_myid_replies_with_sender_id_in_group():
    update = message_update("/myid", chat={"id": -987, "type": "supergroup"}, thread_id=7)
    (sent,) = await feed(update)
    assert (sent.chat_id, sent.text) == (-987, strings.myid_msg.format(42))
    assert sent.reply_parameters.message_id == update.message.message_id
    assert sent.message_thread_id is None


@pytest.mark.asyncio
@pytest.mark.parametrize("key", sorted(QUERY_STRINGS))
async def test_help_callback(key):
    answer, action, sent = await feed(callback_update(key))
    assert isinstance(answer, AnswerCallbackQuery)
    assert answer.callback_query_id == "cb-1"
    assert isinstance(action, SendChatAction)
    assert (action.chat_id, action.action) == (42, "typing")
    assert isinstance(sent, SendMessage)
    assert (sent.chat_id, sent.text) == (42, QUERY_STRINGS[key])
    assert sent.reply_parameters is None
    assert sent.message_thread_id is None
    if key == "codex":
        assert sent.parse_mode == "Markdown"
        assert sent.link_preview_options.is_disabled is True
    else:
        assert sent.parse_mode is None or isinstance(sent.parse_mode, Default)
        assert sent.link_preview_options is None or isinstance(sent.link_preview_options, Default)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failed_method", "completed"),
    [
        ("answer_callback_query", []),
        ("send_chat_action", [AnswerCallbackQuery]),
        ("send_message", [AnswerCallbackQuery, SendChatAction]),
    ],
)
async def test_callback_stops_on_failure(monkeypatch, failed_method, completed):
    bot = RecordingBot()
    fail = AsyncMock(side_effect=RuntimeError)
    monkeypatch.setattr(bot, failed_method, fail)
    logger = Mock()
    monkeypatch.setattr(help, "logger", logger)
    calls = await feed(callback_update("calc"), bot)
    fail.assert_awaited_once()
    assert [type(call) for call in calls] == completed
    if failed_method == "answer_callback_query":
        logger.log_error.assert_not_called()
    else:
        logger.log_error.assert_called_once_with("Callback handler failed for data: calc")
