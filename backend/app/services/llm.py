"""LLM provider contract and selection for chat streaming and summaries (LLM-1, LLM-2, LLM-3).

Callers pass only chat text messages (no case metadata or private fields).
"""

import asyncio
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


_MOCK_CHUNKS: tuple[str, ...] = (
    "سلام! برای اینکه راحت‌تر وسیله‌ی گم‌شده‌تان را پیدا کنیم، ",
    "لطفاً رنگ و مدل دقیق آن را بفرمایید. ",
    "اگر علامت یا مشخصه‌ی خاصی روی آن وجود دارد، ",
    "یا حدودی می‌دانید کجای خودرو جا مانده است، بنویسید.",
)

_MOCK_SUMMARY = (
    "جزئیات وسیله: مسافر گزارش گم شدن یک وسیله در خودرو را ثبت کرده است.\n"
    "نکات نامشخص: رنگ دقیق، مدل و علامت مشخصه‌ی وسیله هنوز ثبت نشده است.\n"
    "سؤال پیشنهادی بعدی: لطفاً رنگ، مدل و محل احتمالی جا ماندن وسیله در خودرو را بفرمایید."
)


def _estimate_text_tokens(text: str) -> int:
    """Return a deterministic, non-negative token estimate for plain text."""
    return sum((len(word) + 3) // 4 for word in text.split())


def _estimate_messages_tokens(messages: Sequence[ChatMessage]) -> int:
    """Return a deterministic, non-negative token estimate for chat input."""
    if not messages:
        return 0
    return sum(_estimate_text_tokens(message.content) + 4 for message in messages) + 3


async def _wait_with_cancel(delay: float, cancel: asyncio.Event | None) -> bool:
    """Wait up to delay seconds without blocking, returning True if cancelled."""
    if cancel is None:
        if delay > 0:
            await asyncio.sleep(delay)
        return False
    if cancel.is_set():
        return True
    if delay <= 0:
        return cancel.is_set()
    try:
        await asyncio.wait_for(cancel.wait(), timeout=delay)
        return True
    except TimeoutError:
        return cancel.is_set()


class MockProvider:
    """Offline mock provider emitting deterministic Persian replies and summaries (LLM-2, LLM-3)."""

    def __init__(
        self,
        *,
        model: str = "mock",
        chunk_delay_seconds: float = 1.0,
        fail_after_chunks: int | None = None,
        fail_on_complete: bool = False,
    ) -> None:
        if chunk_delay_seconds < 0:
            raise ValueError("chunk_delay_seconds must be non-negative")
        if fail_after_chunks is not None and fail_after_chunks < 0:
            raise ValueError("fail_after_chunks must be non-negative")
        self._model = model
        self._chunk_delay_seconds = chunk_delay_seconds
        self._fail_after_chunks = fail_after_chunks
        self._fail_on_complete = fail_on_complete

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        cancel: asyncio.Event | None = None,
    ) -> AsyncIterator[TextChunk | StreamEnd]:
        """Yield 4 Persian TextChunk events spaced by chunk_delay_seconds, then StreamEnd.

        Stops immediately with no StreamEnd when cancel is set, and raises LLMError
        when configured to fail before or after a specific chunk count.
        """
        if cancel is not None and cancel.is_set():
            return
        if self._fail_after_chunks == 0:
            raise LLMError("Mock model is unavailable")

        for index, chunk_text in enumerate(_MOCK_CHUNKS, start=1):
            if await _wait_with_cancel(self._chunk_delay_seconds, cancel):
                return
            yield TextChunk(text=chunk_text)
            if cancel is not None and cancel.is_set():
                return
            if self._fail_after_chunks is not None and index >= self._fail_after_chunks:
                raise LLMError(f"Mock model failed after {index} chunks")

        if cancel is not None and cancel.is_set():
            return

        yield StreamEnd(
            model=self._model,
            input_tokens=_estimate_messages_tokens(messages),
            output_tokens=_estimate_text_tokens("".join(_MOCK_CHUNKS)),
        )

    async def complete(self, messages: Sequence[ChatMessage]) -> TextResult:
        """Return a deterministic Persian mock summary, or raise LLMError on configured failure."""
        if self._fail_on_complete or self._fail_after_chunks == 0:
            raise LLMError("Mock model is unavailable")
        return TextResult(
            text=_MOCK_SUMMARY,
            input_tokens=_estimate_messages_tokens(messages),
            output_tokens=_estimate_text_tokens(_MOCK_SUMMARY),
        )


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
        return MockProvider(fail_after_chunks=resolved.llm_mock_fail_after_chunks)
    return RemoteProvider(resolved)



def _token_count(value: str) -> int:
    return max(1, (len(value) + 3) // 4)
