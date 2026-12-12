import threading

import pytest

from app.routers import random_based
from resources import strings
from tests.app.recording_bot import feed
from tests.app.updates import message_update

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("/pick", [strings.picker_error_msg]),
        ("/pick@stub_test_bot red blue", ["red", "blue"]),
        ("/coin_toss", [strings.coin_toss_prefix_msg + side for side in strings.coin_toss_result]),
    ],
)
async def test_plain_random_sends(command, expected):
    (sent,) = await feed(message_update(command, thread_id=7))
    assert sent.chat_id == 42
    assert sent.text in expected
    assert sent.reply_parameters is None
    assert sent.message_thread_id is None


@pytest.mark.parametrize(
    ("command", "method", "args"),
    [
        ("/roulette 3 1", "russian_roulette", (42, "/roulette 3 1")),
        ("/shoot", "trig_bullet", (42,)),
        ("/flush_bullet", "russian_roulette", (42, "roulette 0 0")),
    ],
)
async def test_roulette_uses_worker_and_plain_send(monkeypatch, command, method, args):
    calls = []

    def record(*arguments):
        calls.append((threading.get_ident(), arguments))
        return "result"

    monkeypatch.setattr(random_based.features, method, record)
    (sent,) = await feed(message_update(command, thread_id=3))
    (call,) = calls
    assert call[0] != threading.get_ident()
    assert call[1] == args
    assert (sent.chat_id, sent.text) == (42, "result")
    assert sent.reply_parameters is None
    assert sent.message_thread_id is None
