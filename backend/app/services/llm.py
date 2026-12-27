"""LLM provider contract and selection for chat streaming and summaries (LLM-1, LLM-2, LLM-3).

Callers pass only chat text messages (no case metadata or private fields).
"""

import asyncio
import re
import time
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
        async def generate() -> AsyncIterator[TextChunk | StreamEnd]:
            started = time.perf_counter()
            prompt = next((m.content for m in reversed(messages) if m.role == "user"), "")
            response = _mock_reply(prompt)
            chunks = [part for part in re.findall(r"\S+\s*", response) if part]
            output_tokens = 0
            for index, chunk in enumerate(chunks):
                if cancel and cancel.is_set():
                    return
                await asyncio.sleep(0.15)
                output_tokens += _token_count(chunk)
                yield TextChunk(chunk)
            if cancel and cancel.is_set():
                return
            yield StreamEnd("telltale-mock", sum(_token_count(m.content) for m in messages), output_tokens)
        return generate()

    async def complete(self, messages: Sequence[ChatMessage]) -> TextResult:
        text = _mock_reply(next((m.content for m in reversed(messages) if m.role == "user"), ""))
        return TextResult(text, sum(_token_count(m.content) for m in messages), _token_count(text))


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
        async def generate() -> AsyncIterator[TextChunk | StreamEnd]:
            try:
                from openai import AsyncOpenAI
                client = AsyncOpenAI(api_key=self._api_key.get_secret_value(), base_url=self._base_url)
                started = time.perf_counter()
                stream = await client.chat.completions.create(
                    model=self._model,
                    messages=[{"role": m.role, "content": m.content} for m in messages],
                    stream=True,
                    stream_options={"include_usage": True},
                )
                input_tokens = output_tokens = 0
                async for part in stream:
                    if cancel and cancel.is_set():
                        await stream.close()
                        return
                    if part.choices and part.choices[0].delta.content:
                        value = part.choices[0].delta.content
                        yield TextChunk(value)
                        output_tokens += _token_count(value)
                    if part.usage:
                        input_tokens = part.usage.prompt_tokens
                        output_tokens = part.usage.completion_tokens
                yield StreamEnd(self._model, input_tokens, output_tokens)
            except Exception as exc:
                raise LLMError("The language model request failed") from exc
        return generate()

    async def complete(self, messages: Sequence[ChatMessage]) -> TextResult:
        try:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(api_key=self._api_key.get_secret_value(), base_url=self._base_url)
            result = await client.chat.completions.create(
                model=self._model,
                messages=[{"role": m.role, "content": m.content} for m in messages],
            )
            text = result.choices[0].message.content or ""
            usage = result.usage
            return TextResult(text, usage.prompt_tokens if usage else 0, usage.completion_tokens if usage else 0)
        except Exception as exc:
            raise LLMError("The language model request failed") from exc


def get_llm_provider(settings: Settings | None = None) -> LLMProvider:
    """Select the configured LLM provider without holding module-level state."""
    resolved = settings if settings is not None else get_settings()
    if resolved.llm_mode == "mock":
        return MockProvider()
    return RemoteProvider(resolved)



def _token_count(value: str) -> int:
    return max(1, (len(value) + 3) // 4)


def _mock_reply(prompt: str) -> str:
    lowered = prompt.lower()
    if any(word in lowered for word in ("color", "colour", "رنگ")):
        return "Thanks. Could you describe the item's color and any distinctive marks?"
    if any(word in lowered for word in ("phone", "bag", "wallet", "headphones", "keys")):
        return "I can help with that. When did you last have the item, and where in the vehicle might you have left it?"
    return "I'm sorry you lost your item. Could you describe its color, brand, and any distinctive features?"
