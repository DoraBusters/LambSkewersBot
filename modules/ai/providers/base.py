from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


class AIError(Exception):
    """Base exception for AI provider errors."""


class AIClientError(AIError):
    """Client-side error (bad request, quota exceeded, etc.)."""


class AIServerError(AIError):
    """Server-side error (temporary provider issue)."""


@dataclass(frozen=True, slots=True)
class AIRequest:
    session_key: tuple[int, int]
    system_prompt: str = field(repr=False)
    text: str = field(repr=False)
    image: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class AIResponse:
    text: str = field(repr=False)


class AsyncAIProvider(Protocol):
    """SDK-independent contract. Generation raises AIClientError, AIServerError or TimeoutError."""

    async def generate(self, request: AIRequest) -> AIResponse: ...
    async def list_models(self) -> list[str]: ...
    async def aclose(self) -> None: ...


@runtime_checkable
class AIProvider(Protocol):
    model: str
    search_enabled: bool

    def ask(self, session_key: tuple, system_prompt: str, text: str, image: bytes | None = None) -> str: ...
    def clear_session(self, session_key: tuple) -> None: ...
    def reset_sessions(self) -> None: ...
    def list_models(self) -> list[str]: ...
    def set_model(self, model_name: str) -> None: ...
    def set_search(self, enabled: bool) -> None: ...
    def supports_search(self) -> bool: ...
    def cleanup_expired(self, timeout: float) -> None: ...
    def close(self) -> None: ...
