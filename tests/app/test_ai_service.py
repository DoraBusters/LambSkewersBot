"""Run the same service contract against both real providers with mocked SDKs."""

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
import pytest_asyncio

from app.ai_service import AIService, SyncProviderAdapter
from app.executor import SyncExecutor
from config import config
from modules.ai.chat import AIChatManager
from modules.ai.providers.base import AIClientError, AIProvider, AIRequest, AIResponse, AIServerError
from modules.ai.providers.gemini import GeminiProvider
from modules.ai.providers.openai import OpenAIProvider
from resources import strings

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture(params=[OpenAIProvider, GeminiProvider])
async def service(request, monkeypatch):
    monkeypatch.setattr(config, "OPENAI_API_KEY", "")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(config, "AI_RATE_LIMIT", 5)
    monkeypatch.setattr(AIChatManager, "_init_provider", lambda self, name: request.param())
    chat = AIChatManager()
    chat.provider.client = MagicMock()
    chat.allow_chat(1)
    executor = SyncExecutor(workers=1)
    executor.start()
    instance = AIService(chat, executor)
    try:
        yield instance
    finally:
        await executor.shutdown()
        await instance.aclose()


async def test_sdk_generation_models_and_close(service):
    provider = service.chat.provider
    assert isinstance(provider, AIProvider)
    client = provider.client
    if isinstance(provider, OpenAIProvider):
        client.responses.create.return_value.output_text = "답변"
        client.models.list.return_value = [SimpleNamespace(id=provider.model)]
    else:
        chat = client.chats.create.return_value
        chat.send_message.return_value = SimpleNamespace(text="답변", candidates=[])
        chat.get_history.return_value = []
        client.models.list.return_value = [SimpleNamespace(name=provider.model, supported_actions=["generateContent"])]

    adapter = SyncProviderAdapter(provider)
    assert await adapter.list_models() == [provider.model]
    assert await service.ask(1, 2, "질문", "ko", "원문", b"photo") == ["답변"]
    assert (1, 2) in provider.sessions
    service.chat.clear_session(1, 2)
    assert not provider.sessions
    await service.aclose()
    await service.aclose()
    client.close.assert_called_once_with()


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (TimeoutError, strings.ask_timeout_msg),
        (AIClientError, strings.ask_client_error_msg),
        (AIServerError, strings.ask_error_msg),
        (RuntimeError, strings.ask_error_msg),
        (None, strings.ask_error_msg),
    ],
)
async def test_same_error_messages_as_telebot(service, monkeypatch, error, expected):
    ask = Mock(side_effect=error, return_value="  ")
    monkeypatch.setattr(service.chat.provider, "ask", ask)
    assert await service.ask(1, 2, "질문", "ko") == [expected]
    assert service.chat.ask(1, 2, "질문", "ko") == [expected]
    assert ask.call_count == 2


async def test_denied_or_rate_limited_questions_skip_provider(service, monkeypatch):
    ask = Mock()
    monkeypatch.setattr(service.chat.provider, "ask", ask)
    assert await service.ask(3, 2, "질문", None) == [strings.ask_not_allowed_msg]
    monkeypatch.setattr(config, "AI_RATE_LIMIT", 0)
    assert await service.ask(1, 2, "질문", None) == [strings.ask_rate_limit_msg]
    ask.assert_not_called()


async def test_cancel_during_generation_leaves_db_worker_free(service, monkeypatch):
    started, release = threading.Event(), threading.Event()
    finished = threading.Event()

    def slow(*args):
        started.set()
        release.wait(5)
        finished.set()
        return "late"

    monkeypatch.setattr(service.chat.provider, "ask", slow)
    task = asyncio.create_task(service.ask(1, 2, "질문", "ko"))
    try:
        async with asyncio.timeout(2):
            while not started.is_set():
                await asyncio.sleep(0.01)
            assert await service.executor.run(lambda: True)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        release.set()
        assert finished.wait(2)


async def test_admin_switch_applies_to_next_request(service, monkeypatch):
    old = service.chat.provider
    replacement = MagicMock(search_enabled=False)
    replacement.ask.return_value = "새 답변"
    monkeypatch.setattr(config, "OPENAI_API_KEY", "test")
    monkeypatch.setattr(service.chat, "_init_provider", lambda name, model: replacement)
    try:
        assert service.chat.switch_provider("openai")
        assert await service.ask(1, 2, "질문", "ko", "원문", b"photo") == ["새 답변"]
        key, prompt, text, image = replacement.ask.call_args.args
        assert key == (1, 2) and "'ko'" in prompt
        assert "원문" in text and "질문" in text and image == b"photo"
        assert not old.sessions
    finally:
        old.close()


async def test_request_and_response_repr_hide_content():
    request = AIRequest((1, 2), "private prompt", "private text", b"private photo")
    assert "private" not in repr(request)
    assert "private" not in repr(AIResponse("private answer"))
