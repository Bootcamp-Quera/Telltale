"""A case that changes hands while an older answer is still on its way (CON-1, CON-2)."""

import asyncio
from uuid import uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Message, User
from app.models.enums import SenderType
from tests import slow_app
from tests.conftest import Login
from tests.helpers import case_in_progress


async def test_late_answer_is_older_and_the_previous_agent_is_rejected(
    client: AsyncClient, db: AsyncSession, login: Login, monkeypatch: pytest.MonkeyPatch
):
    passenger, sara, amir = [await login(name) for name in ("passenger1", "sara", "amir")]
    case_id = await case_in_progress(client, passenger, sara)
    amir_id = await db.scalar(select(User.id).where(User.username == "amir"))
    await db.commit()
    monkeypatch.setattr(slow_app, "DELAY_SECONDS", 1)

    async with AsyncClient(
        transport=ASGITransport(slow_app.app), base_url="http://test"
    ) as slow_client:
        reads = [
            asyncio.create_task(slow_client.get(url, headers=sara))
            for url in (f"/api/cases/{case_id}/agent", "/api/cases/queues/mine")
        ]
        await asyncio.sleep(0.4)
        transferred = await slow_client.post(
            f"/api/cases/{case_id}/transfer", headers=sara, json={"to_agent_id": amir_id}
        )
        assert transferred.status_code == 200, transferred.text
        assert not any(read.done() for read in reads)
        detail, queue = [(await read).json() for read in reads]

    # Both late answers still name Sara, and only the version shows that they are old.
    (listed,) = queue
    for late in (detail, listed):
        assert late["assignee"]["display_name"] == "سارا"
        assert late["version"] < transferred.json()["version"]
    assert transferred.json()["assignee"]["display_name"] == "امیر"

    # Sara's token is still valid, but the case isn't hers.
    codes = [
        (
            await client.post(
                f"/api/cases/{case_id}/agent-replies",
                headers=agent,
                json={"body": body, "client_message_id": str(uuid4())},
            )
        ).status_code
        for agent, body in ((sara, "از سارا"), (amir, "از امیر"))
    ]
    assert codes == [403, 200]
    replies = await db.scalars(
        select(Message.body).where(
            Message.case_id == case_id, Message.sender_type == SenderType.AGENT
        )
    )
    assert replies.all() == ["از امیر"]
