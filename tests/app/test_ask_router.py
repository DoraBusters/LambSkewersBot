import asyncio
import io
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram.methods import DeleteMessage, GetFile, SendMessage
from aiogram.types import File, Message

from app import errors, messaging
from app.blocking import WorkLimiter
from resources import strings
from tests.app.recording_bot import RecordingBot, feed
from tests.app.updates import CHAT, message_update

pytestmark = pytest.mark.asyncio

PHOTO = [{"file_id": "small", "file_unique_id": "s", "width": 1, "height": 1}]
PHOTO += [{"file_id": "large", "file_unique_id": "l", "width": 9, "height": 9}]


def original(**fields):
    return {"message_id": 5, "date": 1765000000, "chat": CHAT, **fields}


class AskBot(RecordingBot):
    """Answers like Telegram where /ask uses the result; `fail` raises for chosen requests."""

    def __init__(self, fail=lambda method: False):
        super().__init__()
        self.fail = fail

    async def __call__(self, method, request_timeout=None):
        result = await super().__call__(method, request_timeout)
        if self.fail(method):
            raise OSError("telegram error")
        if isinstance(method, SendMessage):
            return Message.model_validate({"message_id": 999, "date": 1765000000, "chat": CHAT})
        if isinstance(method, GetFile):
            return File(file_id=method.file_id, file_unique_id="u", file_path=f"path/{method.file_id}")
        return result

    async def download_file(self, file_path, *args, **kwargs):
        return io.BytesIO(f"bytes of {file_path}".encode())

    @property
    def texts(self):
        return [request.text for request in self.requests if isinstance(request, SendMessage)]


async def ask(update, answer=("답변입니다",), bot=None, limiter=None):
    bot = bot or AskBot()
    generate = Mock(side_effect=answer if isinstance(answer, Exception) else None)
    ai_chat = SimpleNamespace(check_access=Mock(return_value=None), ask_authorized=generate)
    ai_chat.ask_authorized.return_value = list(answer) if not isinstance(answer, Exception) else None
    await feed(update, bot, ai_chat=ai_chat, work_limiter=limiter or WorkLimiter(2, 16))
    return bot, ai_chat.ask_authorized


async def test_question_flow():
    bot, ai = await ask(message_update("/ask@stub_test_bot  오늘  뭐 먹지 ", thread_id=3))
    ai.assert_called_once_with(42, 42, "오늘  뭐 먹지", "ko", None, None)
    waiting, delete, answer = bot.requests
    assert (waiting.text, answer.text) == (strings.ask_waiting_msg, "답변입니다")
    assert isinstance(delete, DeleteMessage)
    assert (delete.chat_id, delete.message_id) == (42, 999)
    for sent in (waiting, answer):
        assert sent.reply_parameters.message_id == 10
        assert sent.message_thread_id is None


@pytest.mark.parametrize("update", [message_update("/ask"), message_update(caption="/ask  ", photo=True)])
async def test_empty_question(update):
    bot, ai = await ask(update)
    assert bot.texts == [strings.ask_empty_msg]
    ai.assert_not_called()


@pytest.mark.parametrize(
    ("update", "context", "image"),
    [
        (
            message_update(caption="/ask 뭐야", photo=True, reply_to=original(text="무시")),
            None,
            b"bytes of path/photo-1",
        ),
        (message_update("/ask 뭐야", reply_to=original(text="원문")), "원문", None),
        (message_update("/ask 뭐야", reply_to=original(photo=PHOTO, caption="설명")), "설명", b"bytes of path/large"),
        (message_update("/ask 뭐야", reply_to=original(photo=PHOTO)), None, b"bytes of path/large"),
    ],
)
async def test_context_and_image(update, context, image):
    _, ai = await ask(update)
    ai.assert_called_once_with(42, 42, "뭐야", "ko", context, image)


async def test_photo_download_failure_sends_only_the_error(monkeypatch):
    monkeypatch.setattr("app.routers.ask.logger", Mock())
    bot = AskBot(fail=lambda method: isinstance(method, GetFile))
    _, ai = await ask(message_update(caption="/ask 뭐야", photo=True), bot=bot)
    assert bot.texts == [strings.ask_photo_download_error_msg]
    ai.assert_not_called()


async def test_ai_failure_deletes_waiting_message_and_reports(monkeypatch):
    monkeypatch.setattr(errors, "logger", Mock())
    bot, _ = await ask(message_update("/ask 질문"), RuntimeError("AI failed"))
    assert bot.texts == [strings.ask_waiting_msg, strings.generic_error_msg]
    assert isinstance(bot.requests[1], DeleteMessage)


async def test_delete_failure_does_not_stop_the_answer(monkeypatch):
    monkeypatch.setattr("app.routers.ask.logger", Mock())
    bot = AskBot(fail=lambda method: isinstance(method, DeleteMessage))
    await ask(message_update("/ask 질문"), ["첫 번째", "두 번째"], bot=bot)
    assert bot.texts == [strings.ask_waiting_msg, "첫 번째", "두 번째"]


async def test_at_most_two_run_and_the_overflow_is_told_to_retry():
    limiter, release, started = WorkLimiter(running=2, waiting=1), threading.Event(), []

    def slow(*args):
        started.append(args[2])
        release.wait(5)
        return ["끝"]

    bot = AskBot()
    ai_chat = SimpleNamespace(check_access=lambda *_: None, ask_authorized=slow)
    tasks = []
    for index in range(4):
        update = message_update(f"/ask {index}", chat={**CHAT, "id": 42 + index})
        tasks.append(asyncio.create_task(feed(update, bot, ai_chat=ai_chat, work_limiter=limiter)))
        await asyncio.sleep(0.05)
    assert started == ["0", "1"]
    assert bot.texts == [strings.ask_waiting_msg] * 2 + [strings.busy_msg]

    release.set()
    await asyncio.gather(*tasks)
    assert started == ["0", "1", "2"]
    assert bot.texts.count("끝") == 3


# --- formatted replies ---


async def test_markdown_becomes_entities():
    bot, _ = await ask(message_update("/ask 질문"), ["**bold** and `code`"])
    answer = bot.requests[-1]
    assert answer.text == "bold and code"
    assert [(e.type, e.offset, e.length) for e in answer.entities] == [("bold", 0, 4), ("code", 9, 4)]


async def test_long_answer_is_split_by_utf16_length(monkeypatch):
    monkeypatch.setattr(messaging, "convert", lambda text: (text, []))
    bot, _ = await ask(message_update("/ask 질문"), ["😀" * 3000])
    parts = bot.texts[1:]
    assert len(parts) > 1
    assert "".join(parts) == "😀" * 3000
    assert all(len(part.encode("utf-16-le")) // 2 <= 4090 for part in parts)


async def test_conversion_failure_sends_the_original(monkeypatch):
    monkeypatch.setattr(messaging, "logger", Mock())
    monkeypatch.setattr(messaging, "convert", Mock(side_effect=ValueError))
    bot, _ = await ask(message_update("/ask 질문"), ["**raw**"])
    assert bot.texts == [strings.ask_waiting_msg, "**raw**"]


def _replies(monkeypatch, parts, outcomes):
    bold = SimpleNamespace(to_dict=lambda: {"type": "bold", "offset": 0, "length": 1})
    monkeypatch.setattr(messaging, "logger", Mock())
    monkeypatch.setattr(messaging, "convert", lambda text: (text, []))
    monkeypatch.setattr(
        messaging,
        "split_entities",
        lambda text, entities, max_utf16_len: [(part, [bold] * rich) for part, rich in parts],
    )
    send = AsyncMock(side_effect=outcomes)
    monkeypatch.setattr(messaging, "reply", send)
    return lambda: [(c.args[1], bool(c.args[2:] and c.args[2])) for c in send.await_args_list]


async def test_partial_failure_resends_only_the_rest_as_plain(monkeypatch):
    sent = _replies(monkeypatch, [("A", 1), ("B", 1), ("C", 1)], [None, OSError(), None, None])
    await messaging.reply_markdown(None, "ABC")
    assert sent() == [("A", True), ("B", True), ("B", False), ("C", False)]


async def test_first_part_failure_falls_back_to_plain(monkeypatch):
    sent = _replies(monkeypatch, [("A", 1)], [OSError(), None])
    await messaging.reply_markdown(None, "A")
    assert sent() == [("A", True), ("A", False)]


async def test_unformatted_failure_is_not_repeated(monkeypatch):
    sent = _replies(monkeypatch, [("A", 0)], [OSError()])
    with pytest.raises(OSError):
        await messaging.reply_markdown(None, "A")
    assert sent() == [("A", False)]
