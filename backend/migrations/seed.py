"""Add test accounts, trips and cases. Run from backend/: python -m migrations.seed
Running it again adds nothing.
"""

import asyncio
from datetime import datetime, time, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.db.session import SessionFactory, engine
from app.models import Case, HistoryEvent, Message, Trip, User, Vehicle
from app.models.enums import CaseStatus, EventType, ItemType, SenderType, UserRole

PASSWORD = "telltale-demo"
# A fixed offset, because Windows has no time zone database and Iran has no daylight saving.
TEHRAN = timezone(timedelta(hours=3, minutes=30))


async def seed(session: AsyncSession) -> bool:
    """Save everything in one commit. Return False if the accounts already exist."""
    if await session.scalar(select(User.id).where(User.username == "passenger1")):
        return False

    def user(username: str, display_name: str, role: UserRole) -> User:
        return User(
            username=username,
            display_name=display_name,
            role=role,
            password_hash=hash_password(PASSWORD),
        )

    first = user("passenger1", "مسافر اول", UserRole.PASSENGER)
    second = user("passenger2", "مسافر دوم", UserRole.PASSENGER)
    sara = user("sara", "سارا", UserRole.AGENT)
    amir = user("amir", "امیر", UserRole.AGENT)
    shared = Vehicle(
        plate="۱۲ ب ۳۴۵ ایران ۱۱",
        model="پژو ۲۰۶",
        color="سفید",
        driver_name="رضا کریمی",
    )
    samand = Vehicle(
        plate="۶۷ د ۸۹۱ ایران ۲۲",
        model="سمند",
        color="نقره‌ای",
        driver_name="حسین مرادی",
    )
    tiba = Vehicle(
        plate="۴۵ س ۶۷۸ ایران ۳۳", model="تیبا", color="مشکی", driver_name="علی احمدی"
    )
    session.add_all([first, second, sara, amir, shared, samand, tiba])
    await session.flush()

    today = datetime.now(TEHRAN).date()

    def trip(
        passenger: User,
        vehicle: Vehicle,
        origin: str,
        destination: str,
        days_ago: int,
        end: time,
        minutes: int,
    ) -> Trip:
        ended_at = datetime.combine(today - timedelta(days=days_ago), end, TEHRAN)
        return Trip(
            passenger_id=passenger.id,
            vehicle_id=vehicle.id,
            origin=origin,
            destination=destination,
            started_at=ended_at - timedelta(minutes=minutes),
            ended_at=ended_at,
        )

    # The brief's scenario: same car, one trip after the other. They have no case yet,
    # so the whole flow can be tried from the start.
    session.add_all(
        [
            trip(first, shared, "میدان ونک", "تجریش", 1, time(19, 24), 22),
            trip(second, shared, "تجریش", "سعادت‌آباد", 1, time(19, 51), 20),
        ]
    )
    # Each passenger also went somewhere and came back on an earlier day, in other cars.
    first_samand = trip(first, samand, "میدان ونک", "انقلاب", 3, time(9, 10), 30)
    first_tiba = trip(first, tiba, "انقلاب", "میدان ونک", 3, time(17, 5), 35)
    second_samand = trip(second, samand, "سعادت‌آباد", "آرژانتین", 2, time(12, 40), 35)
    second_tiba = trip(second, tiba, "آرژانتین", "سعادت‌آباد", 2, time(18, 5), 40)
    session.add_all([first_samand, first_tiba, second_samand, second_tiba])
    await session.flush()

    async def add_case(
        on_trip: Trip, item_type: ItemType, description: str, *, waiting: bool = False
    ) -> None:
        case = Case(
            trip_id=on_trip.id,
            client_request_id=uuid4(),
            item_type=item_type,
            status=CaseStatus.WAITING_AGENT if waiting else CaseStatus.ASSISTANT,
        )
        session.add(case)
        await session.flush()
        session.add(
            Message(
                case_id=case.id,
                sender_type=SenderType.PASSENGER,
                sender_id=on_trip.passenger_id,
                client_message_id=uuid4(),
                body=description,
            )
        )
        events = [EventType.CASE_CREATED]
        if waiting:
            events.append(EventType.AGENT_REQUESTED)
        for event_type in events:
            session.add(
                HistoryEvent(
                    event_type=event_type,
                    case_id=case.id,
                    actor_id=on_trip.passenger_id,
                )
            )
            await session.flush()

    # Four independent chats, still with the assistant (PERF-1).
    await add_case(
        first_samand, ItemType.WALLET, "کیف پول قهوه‌ای‌ام توی ماشین جا مونده."
    )
    await add_case(
        first_tiba, ItemType.KEYS, "دسته‌کلیدم افتاده، فکر کنم روی صندلی عقب."
    )
    await add_case(second_samand, ItemType.PHONE, "گوشی‌ام رو روی صندلی جلو جا گذاشتم.")
    await add_case(second_tiba, ItemType.CLOTHING, "شال سرمه‌ای‌ام توی ماشین مونده.")
    # The separate case an agent opens while those four are streaming.
    await add_case(
        first_samand,
        ItemType.BAG,
        "یه کیف پارچه‌ای هم توی صندوق عقب جا گذاشتم.",
        waiting=True,
    )

    await session.commit()
    return True


async def main() -> None:
    async with SessionFactory() as session:
        created = await seed(session)
    await engine.dispose()
    print(
        "Test data added." if created else "Test data already exists. Nothing changed."
    )


if __name__ == "__main__":
    asyncio.run(main())
