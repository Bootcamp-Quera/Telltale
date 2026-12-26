"""LLM provider contract and selection for chat streaming and summaries (LLM-1, LLM-2, LLM-3).

Callers pass only chat text messages (no case metadata or private fields).
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import SecretStr

from app.core.config import Settings, get_settings


@dataclass(frozen=True)
class ChatMessage:
    """One message sent to an LLM provider."""

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class TextChunk:
    """One delta of a streaming reply."""

    text: str


@dataclass(frozen=True)
class StreamEnd:
    """Final event emitted only when a streaming reply completes."""

    model: str
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class TextResult:
    """Result of a non-streaming completion request."""

    text: str
    input_tokens: int
    output_tokens: int


class LLMError(Exception):
    """Provider failure (network, HTTP error, empty or broken stream).

    Kept separate from AppError so callers decide how a model outage affects the user (AI-8).
    """


class LLMProvider(Protocol):
    """Shared contract implemented by mock and remote model providers."""

    def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        cancel: asyncio.Event | None = None,
    ) -> AsyncIterator[TextChunk | StreamEnd]:
        """Yield TextChunk events, then one StreamEnd when complete.

        Raises LLMError on failure. Stops and yields no StreamEnd when cancel is set.
        """
        ...

    async def complete(self, messages: Sequence[ChatMessage]) -> TextResult:
        """Return a non-streaming completion for agent summaries, or raise LLMError."""
        ...


class MockProvider:
    """Offline mock provider (LLM-2). Next step: emit mock chunks and completions."""

    def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        cancel: asyncio.Event | None = None,
    ) -> AsyncIterator[TextChunk | StreamEnd]:
        raise NotImplementedError("MockProvider.stream_chat is not implemented yet")

    async def complete(self, messages: Sequence[ChatMessage]) -> TextResult:
        raise NotImplementedError("MockProvider.complete is not implemented yet")


class RemoteProvider:
    """OpenAI-compatible provider (LLM-1). Next step: make HTTP calls to the remote API."""

    def __init__(self, settings: Settings) -> None:
        self._base_url: str = settings.llm_base_url
        self._api_key: SecretStr = settings.llm_api_key
        self._model: str = settings.llm_model

    def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        cancel: asyncio.Event | None = None,
    ) -> AsyncIterator[TextChunk | StreamEnd]:
        raise NotImplementedError("RemoteProvider.stream_chat is not implemented yet")

    async def complete(self, messages: Sequence[ChatMessage]) -> TextResult:
        raise NotImplementedError("RemoteProvider.complete is not implemented yet")


def get_llm_provider(settings: Settings | None = None) -> LLMProvider:
    """Select the configured LLM provider without holding module-level state."""
    resolved = settings if settings is not None else get_settings()
    if resolved.llm_mode == "mock":
        return MockProvider()
    return RemoteProvider(resolved)
