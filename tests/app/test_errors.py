from functools import partial
from unittest.mock import AsyncMock, Mock, call

import pytest

from app import errors
from resources import strings
from tests.app.recording_bot import RecordingBot, feed
from tests.app.updates import message_update

pytestmark = pytest.mark.asyncio


def assert_error_reply(request):
    assert request.args == (42, strings.generic_error_msg)
    assert request.kwargs.keys() == {"reply_parameters"}
    assert request.kwargs["reply_parameters"].model_dump(exclude_unset=True) == {"message_id": 10}


@pytest.mark.parametrize("command", ["roulette", "shoot", "flush_bullet", "calc", "dday"])
async def test_handler_failure_replies_and_logs_once(monkeypatch, command):
    bot = RecordingBot()
    send = AsyncMock(side_effect=[RuntimeError(), None])
    monkeypatch.setattr(bot, "send_message", send)
    logger = Mock()
    monkeypatch.setattr(errors, "logger", logger)
    text = f"/{command} 1"
    await feed(message_update(text, thread_id=3), bot)
    assert send.await_count == 2
    assert_error_reply(send.await_args)
    assert logger.mock_calls == [call.log_error(f"Handler handle_{command} failed for message: {text}")]


@pytest.mark.parametrize("last_reply_fails", [False, True])
async def test_error_reply_retries_with_legacy_backoff(monkeypatch, last_reply_fails):
    bot = RecordingBot()
    update = message_update("/calc 1")
    delay = AsyncMock()
    monkeypatch.setattr(errors.tenacity, "AsyncRetrying", partial(errors.tenacity.AsyncRetrying, sleep=delay))
    send = AsyncMock(side_effect=[OSError(), OSError(), OSError() if last_reply_fails else None])
    monkeypatch.setattr(bot, "send_message", send)
    logger = Mock()
    monkeypatch.setattr(errors, "logger", logger)

    @errors.safe_handler
    async def broken(message):
        raise ValueError

    await broken(update.message.as_(bot))
    assert send.await_count == 3
    for request in send.await_args_list:
        assert_error_reply(request)
    assert delay.await_args_list == [call(1), call(2)]
    logs = [call.log_error("Handler broken failed for message: /calc 1")]
    if last_reply_fails:
        logs.append(call.log_error("Failed to send error message for broken after retries"))
    assert logger.mock_calls == logs
