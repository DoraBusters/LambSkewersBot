"""Async /ask orchestration over the same settings and sessions as legacy handlers."""

from app.blocking import run_in_daemon_thread
from app.executor import SyncExecutor
from modules.ai.chat import AIChatManager
from modules.ai.providers.base import AIProvider, AIRequest, AIResponse, AsyncAIProvider


class SyncProviderAdapter:
    """Temporary bridge. The caller holds the AI slot, never a shared DB worker."""

    def __init__(self, provider: AIProvider):
        self.provider = provider

    async def generate(self, request: AIRequest) -> AIResponse:
        text = await run_in_daemon_thread(
            self.provider.ask, request.session_key, request.system_prompt, request.text, request.image
        )
        return AIResponse(text)

    async def list_models(self) -> list[str]:
        return await run_in_daemon_thread(self.provider.list_models)

    async def aclose(self) -> None:
        await run_in_daemon_thread(self.provider.close)


class AIService:
    def __init__(self, chat: AIChatManager, executor: SyncExecutor):
        self.chat = chat
        self.executor = executor

    async def ask(
        self,
        chat_id: int,
        user_id: int,
        question: str,
        language_code: str | None,
        context: str | None = None,
        image: bytes | None = None,
    ) -> list[str]:
        prepared = await self.executor.run(
            self.chat.prepare_question, chat_id, user_id, question, language_code, context, image
        )
        if isinstance(prepared, str):
            return [prepared]
        provider, request = prepared
        try:
            adapter: AsyncAIProvider = SyncProviderAdapter(provider)
            response = await adapter.generate(request)
            return self.chat.response_chunks(provider, response.text)
        except Exception as error:
            return self.chat.error_chunks(error, question, context)

    async def aclose(self) -> None:
        await SyncProviderAdapter(self.chat.provider).aclose()
