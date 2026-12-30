"""LLM provider contract and selection for chat streaming and summaries (LLM-1, LLM-2, LLM-3).

Callers pass only chat text messages (no case metadata or private fields).
"""

import asyncio
import logging
import re
import unicodedata
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

from pydantic import SecretStr

from app.core.config import Settings, get_settings

if TYPE_CHECKING:
    from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

# The longest silence, not the longest reply. It must stay below STALE_STREAM_TIMEOUT_SECONDS
# in assistant.py, or a slow reply is taken for one that a crash left behind.
MODEL_TIMEOUT_SECONDS = 30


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

_DETAIL_PATTERNS: dict[str, re.Pattern[str]] = {
    "color": re.compile(
        r"(?<![a-zA-Z0-9\u0600-\u06FF])(?:"
        r"black|white|blue|red|green|yellow|brown|gray|grey|silver|gold|golden|"
        r"pink|purple|orange|navy|beige|maroon|"
        r"مشکی|سیاه|سفید|آبی|قرمز|سرخ|سبز|زرد|قهوه‌ای|قهوه\s+ای|خاکستری|طوسی|"
        r"نقره‌ای|نقره\s+ای|طلایی|صورتی|بنفش|نارنجی|سرمه‌ای|سرمه\s+ای|کرم|بژ|زرشکی|یشمی|فیروزه‌ای|فیروزه\s+ای"
        r")(?![a-zA-Z0-9])",
        re.IGNORECASE,
    ),
    "brand_model": re.compile(
        r"(?<![a-zA-Z0-9\u0600-\u06FF])(?:"
        r"apple|iphone|ipad|macbook|airpods|samsung|galaxy|xiaomi|redmi|poco|"
        r"huawei|honor|sony|lg|asus|lenovo|dell|hp|nokia|motorola|nike|adidas|"
        r"puma|zara|anker|jbl|model\s+[a-z0-9-]+|brand\s+[a-z0-9-]+|"
        r"اپل|آیفون|آیپد|مک‌بوک|مک\s+بوک|ایرپاد|سامسونگ|گلکسی|شیائومی|ردمی|پوکو|"
        r"هواوی|آنر|سونی|ال‌جی|ایسوس|لنوو|دل|اچ‌پی|نوکیا|موتورولا|نایک|نایکی|"
        r"آدیداس|پوما|زارا|ری‌بن|گوچی|انکر|بیسوس|جی‌بی‌ال|"
        r"مدل\s+\S+|برند\s+\S+|مارک\s+\S+"
        r")(?![a-zA-Z0-9])",
        re.IGNORECASE,
    ),
    "marks_contents": re.compile(
        r"(?<![a-zA-Z0-9\u0600-\u06FF])(?:"
        r"stickers?|scratch(?:es|ed)?|crack(?:ed)?|broken|cover|strap|zipper|"
        r"cards?|documents?|cash|money|keys?|keychain|logo|engraving|pattern|contents|"
        r"برچسب|استیکر|خط‌وخش|خط\s+و\s+خش|خراش|ترک|شکست|قاب|کاور|جلد|گارد|"
        r"بند|زیپ|قفل|کارت|مدارک|پاسپورت|گواهینامه|پول|نقد|کلید|جاکلیدی|آویز|لوگو|نوشته|طرح"
        r")(?![a-zA-Z0-9])",
        re.IGNORECASE,
    ),
    "location": re.compile(
        r"(?<![a-zA-Z0-9\u0600-\u06FF])(?:"
        r"seat|rear|backseat|back\s+seat|front|dashboard|trunk|boot|floor|"
        r"console|door\s+pocket|"
        r"صندلی|عقب|جلو|داشبورد|صندوق|کف\s+خودرو|کف\s+ماشین|کف\s+پا|"
        r"زیر\s+صندلی|پشت\s+صندلی|سمت\s+در|کنار\s+در|جیب\s+در|بغل\s+در|کنسول|شاگرد|راننده"
        r")(?![a-zA-Z0-9])",
        re.IGNORECASE,
    ),
    "size_material": re.compile(
        r"(?<![a-zA-Z0-9\u0600-\u06FF])(?:"
        r"small|large|medium|tiny|big|leather|fabric|cloth|canvas|metal|plastic|glass|wood|silicone|denim|"
        r"کوچک|کوچیک|بزرگ|متوسط|چرم|پارچه|برزنت|فلز|پلاستیک|شیشه|چوب|سیلیکون|کتان|جین|مخمل"
        r")(?![a-zA-Z0-9])",
        re.IGNORECASE,
    ),
}

COLOR_DETAIL_PATTERN = _DETAIL_PATTERNS["color"]

_DETAIL_QUESTIONS: dict[str, str] = {
    "color": "لطفاً بفرمایید رنگ وسیله چه بوده است؟ ",
    "brand_model": "لطفاً اگر برند یا مدل آن را به خاطر دارید بنویسید. ",
    "marks_contents": "اگر علامت خاصی مثل برچسب، خط‌وخش یا محتویات داخل آن یادتان هست بفرمایید. ",
    "location": "آیا حدودی می‌دانید وسیله کجای خودرو (مثل صندلی عقب، جلو یا صندوق) جا مانده است؟ ",
    "size_material": "اندازه یا جنس وسیله (مثلاً چرم، پارچه یا فلز) را هم بفرمایید. ",
}


def _build_mock_chunks(messages: Sequence[ChatMessage]) -> tuple[str, ...]:
    """Build 4 deterministic Persian follow-up chunks asking only for missing details (AI-1, LLM-2)."""
    passenger_text = "\n".join(msg.content for msg in messages if msg.role == "user")
    if not passenger_text.strip():
        return _MOCK_CHUNKS

    missing = [key for key, pattern in _DETAIL_PATTERNS.items() if not pattern.search(passenger_text)]
    if len(missing) == len(_DETAIL_PATTERNS):
        return _MOCK_CHUNKS
    if not missing:
        return (
            "ممنون از توضیحات کامل شما! ",
            "جزئیات اصلی وسیله ثبت شده است. ",
            "اگر نکته‌ی تکمیلی دیگری به خاطرتان آمد بفرمایید، ",
            "در غیر این صورت می‌توانید درخواست اتصال به پشتیبان را ثبت کنید.",
        )
    if len(missing) == 1:
        return (
            "ممنون از توضیحاتی که تا اینجا دادید. ",
            "برای تکمیل بررسی، ",
            _DETAIL_QUESTIONS[missing[0]],
            "همین مورد برای پیگیری خیلی کمک‌کننده است.",
        )
    return (
        "ممنون از اطلاعاتی که تا اینجا دادید. ",
        _DETAIL_QUESTIONS[missing[0]],
        _DETAIL_QUESTIONS[missing[1]],
        "پاسخ به همین موارد برای تطبیق سریع‌تر خیلی کمک می‌کند.",
    )

_MOCK_SUMMARY = (
    "جزئیات وسیله: مسافر گزارش گم شدن یک وسیله در خودرو را ثبت کرده است.\n"
    "نکات نامشخص: رنگ دقیق، مدل و علامت مشخصه‌ی وسیله هنوز ثبت نشده است.\n"
    "سؤال پیشنهادی بعدی: لطفاً رنگ، مدل و محل احتمالی جا ماندن وسیله در خودرو را بفرمایید."
)


MESSAGE_OVERHEAD_TOKENS = 4
REQUEST_OVERHEAD_TOKENS = 3


def _is_punctuation(ch: str) -> bool:
    """Return True for Unicode punctuation characters (English, Persian, Arabic, etc.)."""
    return unicodedata.category(ch).startswith("P")


def count_text_tokens(text: str) -> int:
    """Count tokens per AI-4: ceil(len(word) / 4) per word and 1 per punctuation mark."""
    tokens = 0
    word_len = 0
    for ch in text:
        if ch.isspace():
            if word_len:
                tokens += (word_len + 3) // 4
                word_len = 0
        elif _is_punctuation(ch):
            if word_len:
                tokens += (word_len + 3) // 4
                word_len = 0
            tokens += 1
        else:
            word_len += 1
    if word_len:
        tokens += (word_len + 3) // 4
    return tokens


def count_message_tokens(message: ChatMessage) -> int:
    """Count tokens for a single chat message including the 4-token per-message overhead (AI-4)."""
    return count_text_tokens(message.content) + MESSAGE_OVERHEAD_TOKENS


def count_messages_tokens(messages: Sequence[ChatMessage]) -> int:
    """Count tokens for chat messages including 4 per message and 3 per request (AI-4)."""
    if not messages:
        return 0
    return sum(count_message_tokens(message) for message in messages) + REQUEST_OVERHEAD_TOKENS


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

        chunks = _build_mock_chunks(messages)
        for index, chunk_text in enumerate(chunks, start=1):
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
            input_tokens=count_messages_tokens(messages),
            output_tokens=count_text_tokens("".join(chunks)),
        )

    async def complete(self, messages: Sequence[ChatMessage]) -> TextResult:
        """Return a deterministic Persian mock summary, or raise LLMError on configured failure."""
        if self._fail_on_complete or self._fail_after_chunks == 0:
            raise LLMError("Mock model is unavailable")
        return TextResult(
            text=_MOCK_SUMMARY,
            input_tokens=count_messages_tokens(messages),
            output_tokens=count_text_tokens(_MOCK_SUMMARY),
        )


class RemoteProvider:
    """OpenAI-compatible provider, such as OpenRouter or Liara (LLM-1)."""

    def __init__(self, settings: Settings) -> None:
        # Slow to load, so mock mode doesn't load it. main.py does it at startup.
        from openai import AsyncOpenAI

        self._client_class = AsyncOpenAI
        self._base_url: str = settings.llm_base_url
        self._api_key: SecretStr = settings.llm_api_key
        self._model: str = settings.llm_model

    def _client(self) -> "AsyncOpenAI":
        # No hidden retries: the passenger decides, and one message makes one request (MSG-1).
        return self._client_class(
            api_key=self._api_key.get_secret_value(),
            base_url=self._base_url,
            max_retries=0,
            timeout=MODEL_TIMEOUT_SECONDS,
        )

    @staticmethod
    def _failure(exc: Exception) -> LLMError:
        """Log why, without the provider's text, which can repeat part of the key."""
        reason = str(exc) if isinstance(exc, LLMError) else type(exc).__name__
        logger.error(
            "Model request failed: %s status=%s", reason, getattr(exc, "status_code", None)
        )
        return LLMError("The language model request failed")

    @staticmethod
    def _require_finished(finish_reason: str | None) -> None:
        """Only "stop" means the model said everything (HAND-4)."""
        if finish_reason != "stop":
            raise LLMError(f"unfinished reply, finish_reason={finish_reason}")

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        cancel: asyncio.Event | None = None,
    ) -> AsyncIterator[TextChunk | StreamEnd]:
        input_tokens: int | None = None
        output_tokens: int | None = None
        finish_reason: str | None = None
        output_parts: list[str] = []
        try:
            async with (
                self._client() as client,
                await client.chat.completions.create(
                    model=self._model,
                    messages=[{"role": m.role, "content": m.content} for m in messages],
                    stream=True,
                    stream_options={"include_usage": True},
                ) as stream,
            ):
                async for part in stream:
                    if cancel and cancel.is_set():
                        return
                    if part.choices:
                        choice = part.choices[0]
                        finish_reason = choice.finish_reason or finish_reason
                        if choice.delta.content:
                            output_parts.append(choice.delta.content)
                            yield TextChunk(choice.delta.content)
                    if part.usage:
                        input_tokens = part.usage.prompt_tokens
                        output_tokens = part.usage.completion_tokens
            self._require_finished(finish_reason)
            if not any(part.strip() for part in output_parts):
                raise LLMError("empty reply")
        except Exception as exc:
            raise self._failure(exc) from exc
        yield StreamEnd(
            self._model,
            input_tokens if input_tokens is not None else count_messages_tokens(messages),
            output_tokens if output_tokens is not None else count_text_tokens("".join(output_parts)),
        )

    async def complete(self, messages: Sequence[ChatMessage]) -> TextResult:
        try:
            async with self._client() as client:
                result = await client.chat.completions.create(
                    model=self._model,
                    messages=[{"role": m.role, "content": m.content} for m in messages],
                )
            choice = result.choices[0]
            self._require_finished(choice.finish_reason)
            text = choice.message.content or ""
            if not text.strip():
                raise LLMError("empty reply")
        except Exception as exc:
            raise self._failure(exc) from exc
        usage = result.usage
        return TextResult(
            text,
            usage.prompt_tokens if usage else count_messages_tokens(messages),
            usage.completion_tokens if usage else count_text_tokens(text),
        )


def get_llm_provider(settings: Settings | None = None) -> LLMProvider:
    """Select the configured LLM provider without holding module-level state."""
    resolved = settings if settings is not None else get_settings()
    if resolved.llm_mode == "mock":
        return MockProvider(fail_after_chunks=resolved.llm_mock_fail_after_chunks)
    return RemoteProvider(resolved)


def _token_count(value: str) -> int:
    """Compatibility helper for plain-text token counting (AI-4)."""
    return count_text_tokens(value)
