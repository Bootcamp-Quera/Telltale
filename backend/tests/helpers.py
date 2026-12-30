"""Steps that several tests need before the part they check."""

import asyncio
from collections.abc import Awaitable
from uuid import uuid4

from httpx2 import AsyncClient, Response
from sqlalchemy import Select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import engine
from tests.conftest import Login

Headers = dict[str, str]


async def new_case(client: AsyncClient, passenger: Headers) -> dict:
    """A new case that the assistant is answering."""
    trips = (await client.get("/api/trips", headers=passenger)).json()
    created = await client.post(
        "/api/cases",
        headers=passenger,
        json={
            "trip_id": trips[0]["id"],
            "item_type": "headphones",
            "description": "کیس مشکی",
            "client_request_id": str(uuid4()),
            "client_message_id": str(uuid4()),
        },
    )
    assert created.status_code == 201, created.text
    return created.json()


async def waiting_case(client: AsyncClient, passenger: Headers) -> int:
    """A new case waiting for an agent."""
    case_id = (await new_case(client, passenger))["id"]
    requested = await client.post(f"/api/cases/{case_id}/request-agent", headers=passenger)
    assert requested.status_code == 200, requested.text
    return case_id


async def case_in_progress(client: AsyncClient, passenger: Headers, agent: Headers) -> int:
    """A new case of this passenger, accepted by this agent."""
    case_id = await waiting_case(client, passenger)
    claimed = await client.post(f"/api/cases/{case_id}/claim", headers=agent)
    assert claimed.status_code == 200, claimed.text
    return case_id


async def two_cases(client: AsyncClient, login: Login) -> tuple[Headers, Headers, int, int]:
    """Sara, Amir, and a case for each of them from different passengers."""
    first, second, sara, amir = [
        await login(name) for name in ("passenger1", "passenger2", "sara", "amir")
    ]
    return (
        sara,
        amir,
        await case_in_progress(client, first, sara),
        await case_in_progress(client, second, amir),
    )


async def driver_report(client: AsyncClient, agent: Headers, *, car: int = 0) -> tuple[dict, dict]:
    """A new driver report about one of the cars, and the body that would save it again unchanged."""
    vehicles = (await client.get("/api/vehicles", headers=agent)).json()
    body = {
        "vehicle_id": vehicles[car]["id"],
        "item_type": "headphones",
        "description": "کیس مشکی",
        "found_location": "زیر صندلی جلو",
        "found_at": "2026-12-29T16:35:00Z",
        "private_mark": "برچسب مثلثی آبی",
    }
    created = await client.post(
        "/api/items/reports", headers=agent, json={**body, "client_request_id": str(uuid4())}
    )
    assert created.status_code == 201, created.text
    return created.json(), body


async def reserve(
    client: AsyncClient, agent: Headers, item_id: int, case_id: int, reason: str = "رنگ یکسان"
) -> Response:
    return await client.post(
        "/api/reservations",
        headers=agent,
        json={
            "item_id": item_id,
            "case_id": case_id,
            "reason": reason,
            "client_request_id": str(uuid4()),
        },
    )


async def really_at_once(
    db: AsyncSession, row: Select, *requests: Awaitable[Response]
) -> list[Response]:
    """Send requests that must overlap, whatever the speed of the computer.

    The test locks the row they need, waits until PostgreSQL shows all of them waiting,
    and only then lets them go."""
    await db.execute(row.with_for_update())
    tasks = [asyncio.ensure_future(request) for request in requests]
    waiting = text(
        "SELECT count(*) FROM pg_stat_activity"
        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    try:
        async with asyncio.timeout(10):
            while True:
                async with engine.connect() as connection:
                    if await connection.scalar(waiting) == len(tasks):
                        break
                await asyncio.sleep(0.02)
    finally:
        await db.rollback()
    return await asyncio.gather(*tasks)
