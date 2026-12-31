"""Several people writing to one case at the same time."""

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from httpx2 import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Case, InternalNote, Message
from app.models.enums import CaseStatus, MessageStatus, SenderType
from tests.conftest import Login
from tests.helpers import Headers, case_in_progress, new_case, really_at_once


async def test_simultaneous_notes_and_messages_are_all_saved(
    client: AsyncClient, db: AsyncSession, login: Login
):
    passenger, sara, amir = [await login(name) for name in ("passenger1", "sara", "amir")]
    case_id = await case_in_progress(client, passenger, sara)
    version = await db.scalar(select(Case.version).where(Case.id == case_id))
    await db.commit()

    def note(agent: Headers):
        return client.post(
            f"/api/cases/{case_id}/notes",
            headers=agent,
            json={"body": "یادداشت", "client_note_id": str(uuid4())},
        )

    def message():
        return client.post(
            f"/api/cases/{case_id}/messages",
            headers=passenger,
            json={"body": "پیام", "client_message_id": str(uuid4())},
        )

    rounds = 5
    for _ in range(rounds):
        responses = await asyncio.gather(note(sara), note(amir), message())
        assert [response.status_code for response in responses] == [200, 200, 200]

    notes = select(func.count(InternalNote.id)).where(InternalNote.case_id == case_id)
    messages = select(func.count(Message.id)).where(
        Message.case_id == case_id, Message.sender_type == SenderType.PASSENGER
    )
    assert await db.scalar(notes) == rounds * 2
    # The case description is also a passenger message.
    assert await db.scalar(messages) == rounds + 1
    # Every write raised the version, so open browsers learn about each one.
    assert (
        await db.scalar(select(Case.version).where(Case.id == case_id)) == version + rounds * 3
    )


async def test_the_same_note_sent_twice_at_once_is_saved_once(
    client: AsyncClient, db: AsyncSession, login: Login
):
    passenger, sara = [await login(name) for name in ("passenger1", "sara")]
    case_id = await case_in_progress(client, passenger, sara)
    body = {"body": "یادداشت", "client_note_id": str(uuid4())}

    first, second = await asyncio.gather(
        *(client.post(f"/api/cases/{case_id}/notes", headers=sara, json=body) for _ in range(2))
    )

    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json()["id"] == second.json()["id"]
    assert await db.scalar(select(func.count(InternalNote.id))) == 1


async def test_message_waiting_behind_a_close_is_rejected(
    client: AsyncClient, db: AsyncSession, login: Login
):
    passenger, sara = [await login(name) for name in ("passenger1", "sara")]
    case_id = await case_in_progress(client, passenger, sara)

    # Hold the case as a close in progress would, and send a message meanwhile.
    case = await db.scalar(select(Case).where(Case.id == case_id).with_for_update())
    sending = asyncio.create_task(
        client.post(
            f"/api/cases/{case_id}/messages",
            headers=passenger,
            json={"body": "پیام دیرهنگام", "client_message_id": str(uuid4())},
        )
    )
    await asyncio.sleep(0.5)
    assert not sending.done()
    case.status = CaseStatus.CLOSED
    await db.commit()

    response = await sending
    assert response.status_code == 409
    late = select(func.count(Message.id)).where(Message.body == "پیام دیرهنگام")
    assert await db.scalar(late) == 0


async def test_the_same_message_sent_at_once_is_saved_once(
    client: AsyncClient, db: AsyncSession, login: Login
):
    passenger = await login("passenger1")
    case_id = (await new_case(client, passenger))["id"]
    body = {"body": "پیام تکراری", "client_message_id": str(uuid4())}

    responses = await really_at_once(
        db,
        select(Case).where(Case.id == case_id),
        *(
            client.post(f"/api/cases/{case_id}/messages", headers=passenger, json=body)
            for _ in range(4)
        ),
    )

    assert [response.status_code for response in responses] == [200] * 4
    assert len({response.json()["id"] for response in responses}) == 1
    saved = select(func.count(Message.id)).where(Message.body == "پیام تکراری")
    assert await db.scalar(saved) == 1


async def test_reading_a_chat_recovers_a_dead_reply_while_the_case_changes(
    client: AsyncClient, db: AsyncSession, login: Login
):
    passenger = await login("passenger1")
    created = await new_case(client, passenger)
    case_id = created["id"]
    db.add(
        Message(
            case_id=case_id,
            sender_type=SenderType.ASSISTANT,
            reply_to_id=created["messages"][0]["id"],
            body="",
            status=MessageStatus.STREAMING,
            created_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
    )
    await db.commit()

    case = await db.scalar(select(Case).where(Case.id == case_id).with_for_update())
    reading = asyncio.create_task(
        client.get(f"/api/cases/{case_id}/messages", headers=passenger)
    )
    await asyncio.sleep(0.5)
    assert not reading.done()
    case.updated_at = datetime.now(timezone.utc)
    await db.commit()

    response = await reading
    assert response.status_code == 200
    assert response.json()[-1]["status"] == "interrupted"
