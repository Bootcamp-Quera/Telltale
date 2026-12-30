"""The six main scenarios, T1 to T6. Only the model is a mock."""

import asyncio
from uuid import uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.models import Case, HistoryEvent, InternalNote, Item, LlmCall, Message, Reservation, User
from app.models.enums import (
    CaseStatus,
    EventType,
    LlmCallStatus,
    MessageStatus,
    ReservationStatus,
    SenderType,
)
from app.services import assistant
from app.services.llm import MockProvider
from tests.conftest import Login
from tests.helpers import (
    Headers,
    driver_report,
    new_case,
    really_at_once,
    reserve,
    two_cases,
    waiting_case,
)


def message_body(text: str, client_message_id: str | None = None) -> dict:
    return {"body": text, "client_message_id": client_message_id or str(uuid4())}


async def test_t1_passenger_cannot_reach_another_passengers_case(
    client: AsyncClient, db: AsyncSession, login: Login
):
    first, second, sara = [await login(name) for name in ("passenger1", "passenger2", "sara")]
    case_id = await waiting_case(client, second)
    secret = "فقط برای کارشناس‌ها"
    noted = await client.post(
        f"/api/cases/{case_id}/notes",
        headers=sara,
        json={"body": secret, "client_note_id": str(uuid4())},
    )
    assert noted.status_code == 200, noted.text
    first_message = await db.scalar(select(Message.id).where(Message.case_id == case_id))

    async def everything() -> list:
        rows = [
            (await db.execute(select(*table.__table__.columns).order_by(table.id))).all()
            for table in (Case, Message, InternalNote, HistoryEvent, LlmCall)
        ]
        await db.commit()
        return rows

    before = await everything()
    url = f"/api/cases/{case_id}"

    # Changing the ID in the URL: the case doesn't exist for this passenger.
    hidden = [
        await client.get(url, headers=first),
        await client.get(f"{url}/messages", headers=first),
        await client.post(f"{url}/messages", headers=first, json=message_body("سلام")),
        await client.post(f"{url}/request-agent", headers=first),
    ]
    assert [response.status_code for response in hidden] == [404] * 4

    # Agent features are closed, also for the passenger who owns the case.
    for passenger in (first, second):
        agent_only = [
            await client.get(f"{url}/notes", headers=passenger),
            await client.get(f"{url}/agent", headers=passenger),
            await client.get(f"{url}/history", headers=passenger),
            await client.post(f"{url}/claim", headers=passenger),
        ]
        assert [response.status_code for response in agent_only] == [403] * 4
        hidden += agent_only

    # A stream answers 200 before it checks the case, so read what it says.
    stream = await client.post(
        f"{url}/assistant/stream", headers=first, json={"reply_to_id": first_message}
    )
    assert stream.text.startswith("event: error")

    for response in (*hidden, stream):
        assert secret not in response.text
        assert "کیس مشکی" not in response.text
    assert await everything() == before

    # The owner sees the chat, but not the note.
    own = [await client.get(path, headers=second) for path in (url, f"{url}/messages")]
    for response in own:
        assert response.status_code == 200
        assert "کیس مشکی" in response.text
        assert secret not in response.text


async def test_t2_a_repeated_message_is_saved_and_answered_once(
    client: AsyncClient, db: AsyncSession, login: Login, monkeypatch: pytest.MonkeyPatch
):
    model_calls = 0

    class CountingModel(MockProvider):
        def stream_chat(self, messages, *, cancel=None):
            nonlocal model_calls
            model_calls += 1
            return super().stream_chat(messages, cancel=cancel)

    monkeypatch.setattr(
        assistant, "get_llm_provider", lambda: CountingModel(chunk_delay_seconds=0.1)
    )
    passenger = await login("passenger1")
    case_id = (await new_case(client, passenger))["id"]
    body = message_body("بند پارچه‌ای دارد")

    def send(json: dict):
        return client.post(f"/api/cases/{case_id}/messages", headers=passenger, json=json)

    async def answer(message_id: int) -> str:
        response = await client.post(
            f"/api/cases/{case_id}/assistant/stream",
            headers=passenger,
            json={"reply_to_id": message_id},
        )
        return response.text

    async def saved(sender: SenderType) -> list[int]:
        query = (
            select(Message.id)
            .where(Message.case_id == case_id, Message.sender_type == sender)
            .order_by(Message.id)
        )
        ids = list(await db.scalars(query))
        await db.commit()
        return ids

    # The second copy leaves before the first is answered, like an impatient retry.
    case_row = select(Case.id).where(Case.id == case_id)
    copies = await really_at_once(db, case_row, send(body), send(body))
    assert [copy.status_code for copy in copies] == [200, 200]
    message_id = copies[0].json()["id"]
    assert copies[1].json()["id"] == message_id
    assert (await saved(SenderType.PASSENGER))[1:] == [message_id]  # after the description

    # Each copy also asks for an answer, and so does a late third one.
    await asyncio.gather(answer(message_id), answer(message_id))
    assert "event: done" in await answer(message_id)
    assert model_calls == 1
    assert len(await saved(SenderType.ASSISTANT)) == 1

    # The same text with a new ID is a new message.
    again = await send(message_body(body["body"]))
    assert again.status_code == 200
    assert again.json()["id"] != message_id
    assert "event: done" in await answer(again.json()["id"])
    assert (await saved(SenderType.PASSENGER))[1:] == [message_id, again.json()["id"]]
    assert model_calls == 2
    assert len(await saved(SenderType.ASSISTANT)) == 2


async def test_t3_two_agents_accept_at_once_and_one_answers(
    client: AsyncClient, db: AsyncSession, login: Login
):
    passenger, sara, amir = [await login(name) for name in ("passenger1", "sara", "amir")]
    case_id = await waiting_case(client, passenger)

    claims = await really_at_once(
        db,
        select(Case.id).where(Case.id == case_id),
        *(client.post(f"/api/cases/{case_id}/claim", headers=agent) for agent in (sara, amir)),
    )
    assert sorted(claim.status_code for claim in claims) == [200, 409]
    sara_won = claims[0].status_code == 200
    assignee = await db.scalar(
        select(User.username).join(Case, Case.assignee_id == User.id).where(Case.id == case_id)
    )
    assert assignee == ("sara" if sara_won else "amir")
    accepted = select(func.count(HistoryEvent.id)).where(
        HistoryEvent.case_id == case_id, HistoryEvent.event_type == EventType.CASE_ACCEPTED
    )
    assert await db.scalar(accepted) == 1

    replies = await asyncio.gather(
        *(
            client.post(f"/api/cases/{case_id}/agent-replies", headers=agent, json=message_body(text))
            for agent, text in ((sara, "از سارا"), (amir, "از امیر"))
        )
    )
    assert [reply.status_code for reply in replies] == ([200, 403] if sara_won else [403, 200])

    # What the passenger really receives.
    chat = (await client.get(f"/api/cases/{case_id}/messages", headers=passenger)).json()
    from_agents = [message["body"] for message in chat if message["sender_type"] == "agent"]
    assert from_agents == ["از سارا" if sara_won else "از امیر"]


class LiveStream:
    """Reads an assistant reply while it is still arriving. The test client can't, because
    it returns only finished responses."""

    def __init__(self, case_id: int, message_id: int, passenger: Headers) -> None:
        self.text = ""
        self._changed = asyncio.Event()
        self._task = asyncio.create_task(self._read(case_id, message_id, passenger))

    async def _read(self, case_id: int, message_id: int, passenger: Headers) -> Response:
        async def recording_app(scope, receive, send):
            async def record(message):
                self.text += message.get("body", b"").decode()
                self._changed.set()
                await send(message)

            await app(scope, receive, record)

        async with AsyncClient(transport=ASGITransport(recording_app), base_url="http://test") as http:
            return await http.post(
                f"/api/cases/{case_id}/assistant/stream",
                headers=passenger,
                json={"reply_to_id": message_id},
            )

    @property
    def tokens(self) -> int:
        return self.text.count("event: token")

    async def wait_for_tokens(self, count: int) -> None:
        async with asyncio.timeout(5):
            while self.tokens < count:
                self._changed.clear()
                await self._changed.wait()

    async def end(self) -> str:
        async with asyncio.timeout(5):
            return (await self._task).text


async def test_t4_accepting_the_case_stops_the_assistant(
    client: AsyncClient, db: AsyncSession, login: Login
):
    passenger, sara = await login("passenger1"), await login("sara")
    case = await new_case(client, passenger)
    case_id, question_id = case["id"], case["messages"][0]["id"]

    # The normal mock sends one of its four chunks per second.
    stream = LiveStream(case_id, question_id, passenger)
    await stream.wait_for_tokens(1)

    # Asking for an agent, and an agent who only looks at the chat, don't stop the reply.
    requested = await client.post(f"/api/cases/{case_id}/request-agent", headers=passenger)
    assert (requested.status_code, requested.json()["status"]) == (200, "waiting_agent")
    seen = [
        await client.get(f"/api/cases/{case_id}/{page}", headers=sara)
        for page in ("agent", "messages")
    ]
    assert [page.status_code for page in seen] == [200, 200]
    await stream.wait_for_tokens(2)

    claimed = await client.post(f"/api/cases/{case_id}/claim", headers=sara)
    assert claimed.status_code == 200, claimed.text
    replied = await client.post(
        f"/api/cases/{case_id}/agent-replies", headers=sara, json=message_body("سلام، سارا هستم")
    )
    assert replied.status_code == 200, replied.text

    received = await stream.end()
    assert stream.tokens == 2  # nothing after the agent was assigned
    assert "event: interrupted" in received
    assert "event: done" not in received

    # The unfinished reply is kept only as a mark, without its text.
    rows = await db.execute(
        select(Message.sender_type, Message.status, Message.body)
        .where(Message.case_id == case_id)
        .order_by(Message.id)
    )
    assert rows.all() == [
        (SenderType.PASSENGER, MessageStatus.COMPLETE, "کیس مشکی"),
        (SenderType.ASSISTANT, MessageStatus.INTERRUPTED, ""),
        (SenderType.AGENT, MessageStatus.COMPLETE, "سلام، سارا هستم"),
    ]
    assert await db.scalar(select(Case.status).where(Case.id == case_id)) == CaseStatus.IN_PROGRESS

    # From now on the assistant stays silent, even if the passenger's page retries.
    retried = await client.post(
        f"/api/cases/{case_id}/assistant/retry", headers=passenger, json={"reply_to_id": question_id}
    )
    assert "human_support" in retried.text
    calls = await db.scalars(select(LlmCall.status).where(LlmCall.case_id == case_id))
    assert calls.all() == [LlmCallStatus.INTERRUPTED]


async def test_t5_one_item_is_reserved_at_once_for_two_cases(
    client: AsyncClient, db: AsyncSession, login: Login
):
    sara, amir, sara_case, amir_case = await two_cases(client, login)
    item_id = (await driver_report(client, sara))[0]["item_id"]

    results = await really_at_once(
        db,
        select(Item.id).where(Item.id == item_id),
        reserve(client, sara, item_id, sara_case),
        reserve(client, amir, item_id, amir_case),
    )
    assert sorted(result.status_code for result in results) == [201, 409]
    winner, loser = (
        (sara_case, amir_case) if results[0].status_code == 201 else (amir_case, sara_case)
    )

    reservations = await db.execute(select(Reservation.case_id, Reservation.status))
    assert reservations.all() == [(winner, ReservationStatus.ACTIVE)]
    history = select(HistoryEvent.case_id).where(HistoryEvent.event_type == EventType.ITEM_RESERVED)
    assert (await db.scalars(history)).all() == [winner]
    # Only the winner's passenger is told, and the other case goes on.
    told = select(Message.case_id).where(Message.sender_type == SenderType.SYSTEM)
    assert (await db.scalars(told)).all() == [winner]
    assert await db.scalar(select(Case.status).where(Case.id == loser)) == CaseStatus.IN_PROGRESS

    # Both agents see the same result.
    for agent in (sara, amir):
        (item,) = (await client.get("/api/items", headers=agent)).json()
        assert (item["status"], item["reservation"]["case_id"]) == ("reserved", winner)


async def test_t6_repeating_an_old_cancel_keeps_the_new_reservation(
    client: AsyncClient, db: AsyncSession, login: Login
):
    sara, amir, sara_case, amir_case = await two_cases(client, login)
    item_id = (await driver_report(client, sara))[0]["item_id"]
    first = (await reserve(client, sara, item_id, sara_case)).json()["id"]

    def cancel_first():
        return client.post(
            f"/api/reservations/{first}/cancel", headers=sara, json={"reason": "رنگ متفاوت"}
        )

    assert (await cancel_first()).status_code == 200
    reserved = await reserve(client, amir, item_id, amir_case)
    assert reserved.status_code == 201, reserved.text
    second = reserved.json()["id"]
    messages = await db.scalar(select(func.count(Message.id)))
    await db.commit()

    repeated = await cancel_first()
    assert (repeated.status_code, repeated.json()["status"]) == (200, "cancelled")

    reservations = await db.execute(
        select(Reservation.id, Reservation.status).order_by(Reservation.id)
    )
    assert reservations.all() == [
        (first, ReservationStatus.CANCELLED),
        (second, ReservationStatus.ACTIVE),
    ]
    cancels = await db.scalars(
        select(HistoryEvent.reservation_id).where(
            HistoryEvent.event_type == EventType.RESERVATION_CANCELLED
        )
    )
    assert cancels.all() == [first]
    assert await db.scalar(select(func.count(Message.id))) == messages
