"""The seeded scenario (AUTH-5)."""

from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Case, Trip, User
from app.models.enums import CaseStatus
from migrations.seed import TEHRAN, seed


async def test_both_passengers_left_the_same_car(db: AsyncSession, seeded: None):
    async def last_trip(username: str) -> Trip:
        query = select(Trip).join(User, Trip.passenger_id == User.id)
        trip = await db.scalar(
            query.where(User.username == username).order_by(Trip.ended_at.desc()).limit(1)
        )
        assert trip is not None
        return trip

    first, second = await last_trip("passenger1"), await last_trip("passenger2")
    assert f"{first.ended_at.astimezone(TEHRAN):%H:%M}" == "19:24"
    assert f"{second.ended_at.astimezone(TEHRAN):%H:%M}" == "19:51"
    assert first.vehicle_id == second.vehicle_id
    assert first.ended_at < second.started_at


async def test_four_chats_and_one_waiting_case(db: AsyncSession, seeded: None):
    statuses = Counter(await db.scalars(select(Case.status)))
    assert statuses == {CaseStatus.ASSISTANT: 4, CaseStatus.WAITING_AGENT: 1}


async def test_seeding_twice_adds_nothing(db: AsyncSession):
    async def counts() -> list[int | None]:
        return [
            await db.scalar(select(func.count()).select_from(model)) for model in (User, Trip, Case)
        ]

    assert await seed(db) is True
    before = await counts()
    assert await seed(db) is False
    assert await counts() == before == [4, 6, 5]
