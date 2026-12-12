import pytest
from aiogram.methods import SendMessage

from resources import strings
from tests.app.recording_bot import feed
from tests.app.updates import message_update

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("text", ["/ping", "/ping@stub_test_bot", "/ping extra words"])
async def test_ping_sends_working_message(text):
    sent = await feed(message_update(text))

    assert len(sent) == 1
    assert isinstance(sent[0], SendMessage)
    assert sent[0].chat_id == 42
    assert sent[0].text == strings.working_msg
    assert sent[0].reply_parameters is None
    assert sent[0].message_thread_id is None


async def test_ping_for_another_bot_is_ignored():
    """D-18: '/ping@other_bot' is not for this bot."""
    assert await feed(message_update("/ping@other_bot")) == []


async def test_photo_caption_ping_is_ignored():
    assert await feed(message_update(caption="/ping", photo=True)) == []
