"""Live updates. The stream never ends, so these tests read it without the HTTP client."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from httpx2 import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.updates import events
from app.db.session import SessionFactory
from app.models import Case, User
from tests.conftest import Login
from tests.helpers import driver_report

Update = tuple[str, dict]


class Listener:
    """One open browser."""

    def __init__(self, stream: AsyncIterator[str]) -> None:
        self._stream = stream

    async def until(self, wanted: str, case_id: int | None = None) -> list[Update]:
        """Everything received up to this update, which must arrive within 3 seconds."""
        received: list[Update] = []
        async with asyncio.timeout(3):
            async for chunk in self._stream:
                if not chunk.startswith("event: "):
                    continue
                name, data = chunk.removeprefix("event: ").strip().split("\ndata: ")
                received.append((name, json.loads(data)))
                if name == wanted and case_id in (None, received[-1][1].get("case_id")):
                    return received
        raise AssertionError("The stream ended")


@asynccontextmanager
async def listening(db: AsyncSession, username: str) -> AsyncIterator[Listener]:
    user = await db.scalar(select(User).where(User.username == username))
    await db.commit()
    stream = (await events(user)).body_iterator
    try:
        yield Listener(stream)
    finally:
        await stream.aclose()


async def _touch(session: AsyncSession, case_id: int) -> None:
    case = await session.get(Case, case_id, populate_existing=True)
    case.updated_at = func.now()
    await session.flush()


async def test_agents_hear_about_every_kind_of_item_change(
    client: AsyncClient, db: AsyncSession, login: Login
):
    sara = await login("sara")
    first, body = await driver_report(client, sara)
    async with listening(db, "amir") as amir:
        # The first one only says that the page is connected.
        await amir.until("items_update")

        second, _ = await driver_report(client, sara)
        await amir.until("items_update")

        await client.put(
            f"/api/items/reports/{first['id']}", headers=sara, json={**body, "description": "سرمه‌ای"}
        )
        await amir.until("items_update")

        merged = await client.post(
            f"/api/items/{first['item_id']}/merge",
            headers=sara,
            json={"duplicate_item_id": second["item_id"]},
        )
        assert merged.status_code == 200, merged.text
        await amir.until("items_update")


async def test_passengers_hear_nothing_about_items(
    client: AsyncClient, db: AsyncSession, login: Login
):
    sara = await login("sara")
    async with listening(db, "passenger1") as passenger:
        own_case = await db.scalar(
            select(Case.id).where(Case.trip.has(passenger_id=1)).order_by(Case.id)
        )
        await db.commit()
        await driver_report(client, sara)
        await asyncio.sleep(1.2)
        await _touch(db, own_case)
        await db.commit()
        received = await passenger.until("case_update", own_case)
        assert {name for name, _ in received} == {"case_update"}
        assert all("assignee_id" not in data for _, data in received)


async def test_a_change_that_commits_late_is_not_missed(db: AsyncSession, seeded: None):
    """updated_at is the start of a transaction, so a slow one commits with an old time."""
    slow_case, quick_case = (await db.scalars(select(Case.id).order_by(Case.id).limit(2))).all()
    await db.commit()
    async with listening(db, "sara") as sara, SessionFactory() as slow, SessionFactory() as quick:
        await sara.until("items_update")
        await _touch(slow, slow_case)
        await asyncio.sleep(0.2)
        await _touch(quick, quick_case)
        await quick.commit()
        await sara.until("case_update", quick_case)
        version = await slow.scalar(select(Case.version).where(Case.id == slow_case))
        await slow.commit()
        async with asyncio.timeout(3):
            while True:
                received = await sara.until("case_update", slow_case)
                if received[-1][1]["version"] == version:
                    break
