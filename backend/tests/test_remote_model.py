"""The real model connection, against a local server that speaks the OpenAI protocol.

No internet or key is needed (LLM-1, LLM-3, HAND-4)."""

import asyncio
import json
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from httpx2 import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import LlmCall, Message
from app.models.enums import LlmCallStatus, MessageStatus, SenderType
from app.services import llm
from tests.conftest import Login
from tests.helpers import new_case

KEY = "key-only-for-this-test"


def chunk(text: str | None = None, finish: str | None = None, usage: dict | None = None) -> str:
    choice = {"index": 0, "delta": {"content": text} if text else {}, "finish_reason": finish}
    data = {
        "id": "chatcmpl-1",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "test-model",
        "choices": [] if usage else [choice],
        "usage": usage,
    }
    return f"data: {json.dumps(data)}\n\n"


class FakeProvider:
    """Answers like OpenRouter or Liara. `behaviour` says how the answer goes wrong."""

    def __init__(self) -> None:
        self.behaviour = "complete"
        self.requests: list[tuple[str, dict]] = []
        self.app = FastAPI()
        self.app.post("/v1/chat/completions")(self.answer)

    async def answer(self, request: Request):
        self.requests.append((request.headers["authorization"], await request.json()))
        if self.behaviour == "wrong key":
            return JSONResponse({"error": {"message": f"Bad key {KEY}", "code": 401}}, 401)
        if not self.requests[-1][1].get("stream"):
            finish = "length" if self.behaviour == "too long" else "stop"
            # Like the real one: a chat that ends with a reply looks finished, so it says nothing.
            answered = self.requests[-1][1]["messages"][-1]["role"] == "assistant"
            message = {"role": "assistant", "content": "" if answered else "جزئیات وسیله: کیس مشکی"}
            return {
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "created": 0,
                "model": "test-model",
                "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 6, "total_tokens": 36},
            }
        return StreamingResponse(self.stream(), media_type="text/event-stream")

    async def stream(self) -> AsyncIterator[str]:
        yield chunk("رنگ کیس ")
        yield chunk("چه بود؟")
        match self.behaviour:
            case "complete":
                yield chunk(finish="stop")
                yield chunk(usage={"prompt_tokens": 40, "completion_tokens": 7, "total_tokens": 47})
                yield "data: [DONE]\n\n"
            case "too long":
                yield chunk(finish="length")
                yield "data: [DONE]\n\n"
            case "error inside":
                yield 'data: {"error": {"message": "Provider disconnected", "code": 502}}\n\n'
            case "connection lost":
                raise ConnectionError
            case "silent":
                await asyncio.sleep(3)
            case "ends early":
                return


@pytest.fixture
async def provider(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[FakeProvider]:
    fake = FakeProvider()
    server = uvicorn.Server(uvicorn.Config(fake.app, port=0, log_level="critical"))
    running = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_mode", "remote")
    monkeypatch.setattr(settings, "llm_base_url", f"http://127.0.0.1:{port}/v1")
    monkeypatch.setattr(settings, "llm_api_key", type(settings.llm_api_key)(KEY))
    monkeypatch.setattr(settings, "llm_model", "test-model")
    yield fake
    server.should_exit = True
    await running


async def test_real_reply_is_streamed_and_saved(
    client: AsyncClient, db: AsyncSession, login: Login, provider: FakeProvider
):
    passenger, sara = await login("passenger1"), await login("sara")
    case = await new_case(client, passenger)
    await client.post(
        f"/api/cases/{case['id']}/notes",
        headers=sara,
        json={"body": "یادداشت محرمانه", "client_note_id": str(uuid4())},
    )

    answer = await client.post(
        f"/api/cases/{case['id']}/assistant/stream",
        headers=passenger,
        json={"reply_to_id": case["messages"][0]["id"]},
    )
    assert answer.text.count("event: token") == 2
    assert "event: done" in answer.text

    reply = (
        await db.execute(
            select(Message.body, Message.status).where(
                Message.case_id == case["id"], Message.sender_type == SenderType.ASSISTANT
            )
        )
    ).one()
    assert tuple(reply) == ("رنگ کیس چه بود؟", MessageStatus.COMPLETE)
    call = await db.scalar(select(LlmCall).where(LlmCall.case_id == case["id"]))
    assert (call.status, call.input_tokens, call.output_tokens) == (LlmCallStatus.COMPLETE, 40, 7)

    # The key goes in the header, and the model gets only this case's chat.
    ((key, body),) = provider.requests
    assert key == f"Bearer {KEY}"
    assert body["model"] == "test-model"
    assert [message["role"] for message in body["messages"]] == ["system", "user"]
    assert body["messages"][1]["content"] == "کیس مشکی"
    assert "محرمانه" not in json.dumps(body, ensure_ascii=False)


@pytest.mark.parametrize(
    "behaviour",
    ["too long", "ends early", "connection lost", "error inside", "silent", "wrong key"],
)
async def test_unfinished_reply_is_never_saved_as_complete(
    client: AsyncClient,
    db: AsyncSession,
    login: Login,
    provider: FakeProvider,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    behaviour: str,
):
    monkeypatch.setattr(llm, "MODEL_TIMEOUT_SECONDS", 1, raising=False)
    provider.behaviour = behaviour
    passenger = await login("passenger1")
    case = await new_case(client, passenger)

    answer = await client.post(
        f"/api/cases/{case['id']}/assistant/stream",
        headers=passenger,
        json={"reply_to_id": case["messages"][0]["id"]},
    )
    assert "event: error" in answer.text
    assert "event: done" not in answer.text

    rows = await db.execute(
        select(Message.body, Message.status)
        .where(Message.case_id == case["id"])
        .order_by(Message.id)
    )
    assert rows.all() == [
        ("کیس مشکی", MessageStatus.COMPLETE),
        ("", MessageStatus.INTERRUPTED),
    ]
    assert await db.scalar(select(LlmCall.status)) == LlmCallStatus.FAILED
    assert len(provider.requests) == 1  # a hidden second try would cost money
    # The log says why, but never shows the key.
    assert "Model request failed" in caplog.text
    assert KEY not in caplog.text


@pytest.mark.parametrize(
    ("behaviour", "status"), [("complete", "ready"), ("too long", "failed"), ("wrong key", "failed")]
)
async def test_summary_from_the_real_model(
    client: AsyncClient, login: Login, provider: FakeProvider, behaviour: str, status: str
):
    passenger, sara = await login("passenger1"), await login("sara")
    case = await new_case(client, passenger)
    provider.behaviour = "complete"
    await client.post(
        f"/api/cases/{case['id']}/assistant/stream",
        headers=passenger,
        json={"reply_to_id": case["messages"][0]["id"]},
    )
    provider.behaviour = behaviour
    summary = await client.post(f"/api/cases/{case['id']}/summaries", headers=sara)
    assert (summary.status_code, summary.json()["status"]) == (201, status)
    assert len(provider.requests) == 2  # the reply and the summary
