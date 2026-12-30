"""The model or the whole backend fails in the middle of a reply (REL-1, OBS-1)."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx2 import AsyncClient, TransportError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LlmCall, Message
from app.models.enums import LlmCallStatus, MessageStatus
from app.services import assistant
from app.services.llm import MockProvider
from tests.conftest import Login
from tests.helpers import Headers, new_case
from tests.live_server import LiveServer


async def stored_messages(db: AsyncSession, case_id: int) -> list[tuple]:
    rows = await db.execute(
        select(Message.body, Message.status).where(Message.case_id == case_id).order_by(Message.id)
    )
    await db.commit()
    return [tuple(row) for row in rows]


async def model_requests(db: AsyncSession, case_id: int) -> list[LlmCallStatus]:
    query = select(LlmCall.status).where(LlmCall.case_id == case_id).order_by(LlmCall.id)
    statuses = list(await db.scalars(query))
    await db.commit()
    return statuses


async def assert_passenger_can_continue(
    client: AsyncClient, db: AsyncSession, passenger: Headers, case: dict
) -> None:
    """The report is there, the reply is marked incomplete, and both ways forward work."""
    url, question = f"/api/cases/{case['id']}", case["messages"][0]
    chat = (await client.get(f"{url}/messages", headers=passenger)).json()
    assert [(message["sender_type"], message["status"]) for message in chat] == [
        ("passenger", "complete"),
        ("assistant", "interrupted"),
    ]
    assert chat[0]["body"] == question["body"]
    assert chat[1]["body"] == ""

    retried = await client.post(
        f"{url}/assistant/retry", headers=passenger, json={"reply_to_id": question["id"]}
    )
    assert "event: done" in retried.text
    # The same reply is now complete, and the question was not saved again.
    report, reply = await stored_messages(db, case["id"])
    assert report == (question["body"], MessageStatus.COMPLETE)
    assert reply[0] and reply[1] == MessageStatus.COMPLETE


async def assert_agent_can_take_over(
    client: AsyncClient, passenger: Headers, agent: Headers, case_id: int
) -> None:
    """The passenger asks for an agent instead of a retry."""
    requested = await client.post(f"/api/cases/{case_id}/request-agent", headers=passenger)
    assert (requested.status_code, requested.json()["status"]) == (200, "waiting_agent")
    claimed = await client.post(f"/api/cases/{case_id}/claim", headers=agent)
    assert (claimed.status_code, claimed.json()["status"]) == (200, "in_progress")


async def test_model_fails_in_the_middle_of_a_reply(
    client: AsyncClient, db: AsyncSession, login: Login, monkeypatch: pytest.MonkeyPatch
):
    passenger, sara = await login("passenger1"), await login("sara")
    cases = [await new_case(client, passenger) for _ in range(2)]

    def use_model(**settings):
        model = MockProvider(chunk_delay_seconds=0.05, **settings)
        monkeypatch.setattr(assistant, "get_llm_provider", lambda: model)

    use_model(fail_after_chunks=2)
    for case in cases:
        broken = await client.post(
            f"/api/cases/{case['id']}/assistant/stream",
            headers=passenger,
            json={"reply_to_id": case["messages"][0]["id"]},
        )
        assert broken.text.count("event: token") == 2
        assert "event: error" in broken.text
        assert "event: done" not in broken.text
        assert await model_requests(db, case["id"]) == [LlmCallStatus.FAILED]

    # The agent doesn't need the model.
    await assert_agent_can_take_over(client, passenger, sara, cases[1]["id"])

    use_model()
    await assert_passenger_can_continue(client, db, passenger, cases[0])
    assert await model_requests(db, cases[0]["id"]) == [
        LlmCallStatus.FAILED,
        LlmCallStatus.COMPLETE,
    ]


@pytest.fixture
async def server(db: AsyncSession, tmp_path: Path) -> AsyncIterator[LiveServer]:
    live = LiveServer(tmp_path / "server.log")
    await live.start()
    yield live
    live.kill()


async def test_backend_dies_in_the_middle_of_a_reply(
    client: AsyncClient, db: AsyncSession, login: Login, server: LiveServer
):
    passenger, sara = await login("passenger1"), await login("sara")
    cases = [await new_case(client, passenger) for _ in range(2)]

    async def read_until_the_crash(case: dict) -> None:
        body = {"reply_to_id": case["messages"][0]["id"]}
        url = f"/api/cases/{case['id']}/assistant/stream"
        received = ""
        async with live.stream("POST", url, headers=passenger, json=body) as response:
            async for text in response.aiter_text():
                received += text
                if received.count("event: token") == 2:
                    server.kill()

    async with AsyncClient(base_url=server.url, timeout=10) as live:
        for case in cases:
            with pytest.raises(TransportError):
                await read_until_the_crash(case)
            # Nobody could clean up, but the unfinished text was never saved.
            assert await stored_messages(db, case["id"]) == [
                (case["messages"][0]["body"], MessageStatus.COMPLETE),
                ("", MessageStatus.STREAMING),
            ]
            await server.start()

        await assert_passenger_can_continue(live, db, passenger, cases[0])
        await assert_agent_can_take_over(live, passenger, sara, cases[1]["id"])

    assert await model_requests(db, cases[0]["id"]) == [
        LlmCallStatus.INTERRUPTED,
        LlmCallStatus.COMPLETE,
    ]
    assert f"llm_call case_id={cases[0]['id']} purpose=chat status=complete" in server.log
