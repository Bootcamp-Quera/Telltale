import asyncio
import pytest

from app.services.llm import ChatMessage, MockProvider, StreamEnd, TextChunk, _token_count
from app.services.events import sse


@pytest.mark.asyncio
async def test_mock_provider_streams_incremental_text_without_credentials():
    provider = MockProvider()
    parts = [part async for part in provider.stream_chat([ChatMessage("user", "I lost my phone")])]
    assert any(isinstance(part, TextChunk) for part in parts)
    assert isinstance(parts[-1], StreamEnd)
    assert "".join(part.text for part in parts if isinstance(part, TextChunk))


@pytest.mark.asyncio
async def test_mock_provider_honours_cancellation():
    provider = MockProvider()
    cancel = asyncio.Event()
    cancel.set()
    parts = [part async for part in provider.stream_chat([ChatMessage("user", "phone")], cancel=cancel)]
    assert parts == []


@pytest.mark.asyncio
async def test_mock_completion_is_deterministic():
    provider = MockProvider()
    messages = [ChatMessage("user", "I lost my blue wallet")]
    assert await provider.complete(messages) == await provider.complete(messages)


def test_token_estimate_and_sse_encoding():
    assert _token_count("four") == 1
    assert sse("token", {"text": "hello"}).startswith("event: token\ndata:")
