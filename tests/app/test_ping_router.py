import pytest
from aiogram import Bot, Dispatcher
from aiogram.methods import GetMe, SendMessage
from aiogram.types import BotFullInfo

from app.routers import build_router
from resources import strings
from tests.app.updates import message_update

pytestmark = pytest.mark.asyncio


# getMe result: every required capability flag False, then the identity fields.
_BOT_INFO = {
    **dict.fromkeys(
        (name for name, field in BotFullInfo.model_fields.items() if field.is_required() and field.annotation is bool),
        False,
    ),
    "id": 42,
    "is_bot": True,
    "first_name": "Stub",
    "username": "stub_test_bot",
}


class RecordingBot(Bot):
    """Bot that records API methods instead of sending them."""

    def __init__(self):
        super().__init__("42:TEST")
        self.requests = []

    async def __call__(self, method, request_timeout=None):
        if isinstance(method, GetMe):
            return BotFullInfo.model_validate(_BOT_INFO)
        self.requests.append(method)
        return None


async def _feed(update):
    bot = RecordingBot()
    dispatcher = Dispatcher()
    dispatcher.include_router(build_router())
    await dispatcher.feed_update(bot, update)
    return [request for request in bot.requests if isinstance(request, SendMessage)]


@pytest.mark.parametrize("text", ["/ping", "/ping@stub_test_bot", "/ping extra words"])
async def test_ping_sends_working_message(text):
    sent = await _feed(message_update(text))

    assert len(sent) == 1
    assert sent[0].chat_id == 42
    assert sent[0].text == strings.working_msg
    assert sent[0].reply_parameters is None
    assert sent[0].message_thread_id is None


async def test_ping_for_another_bot_is_ignored():
    """D-18: '/ping@other_bot' is not for this bot."""
    assert await _feed(message_update("/ping@other_bot")) == []


async def test_photo_caption_ping_is_ignored():
    assert await _feed(message_update(caption="/ping", photo=True)) == []
