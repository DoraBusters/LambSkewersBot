import datetime
from types import SimpleNamespace

import pytest

from app.routers import dday
from resources import strings
from tests.app.recording_bot import feed
from tests.app.updates import message_update

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("/dday 2026 12 7", strings.day_dest_msg),
        ("/dday@stub_test_bot 2026 12 9", "2" + strings.day_left_msg),
        ("/dday 2026 12 4", "3" + strings.day_passed_msg),
        ("/dday", strings.day_out_of_range_msg),
        ("/dday 2026 2 30", strings.day_out_of_range_msg),
        ("/dday 2026 12 7 extra", strings.day_out_of_range_msg),
        ("/dday 2026 12 /dday 7 9", strings.day_dest_msg),
    ],
)
async def test_dday_replies(monkeypatch, command, expected):
    class FrozenDatetime(datetime.datetime):
        @classmethod
        def now(cls):
            return cls(2026, 12, 7, 23, 59)

    monkeypatch.setattr(dday, "datetime", SimpleNamespace(datetime=FrozenDatetime, date=datetime.date))
    (sent,) = await feed(message_update(command, thread_id=3))
    assert (sent.chat_id, sent.text) == (42, expected)
    assert sent.reply_parameters.message_id == 10
    assert sent.message_thread_id is None
