"""A passenger's own trips, and the agents' car list (AUTH-3, ITEM-1)."""

import pytest
from httpx2 import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Trip, User
from tests.conftest import Login


async def trip_ids(db: AsyncSession, username: str) -> list[int]:
    """Newest first."""
    query = select(Trip.id).join(User, Trip.passenger_id == User.id)
    trips = await db.scalars(
        query.where(User.username == username).order_by(Trip.started_at.desc())
    )
    return list(trips)


@pytest.mark.parametrize("username", ["passenger1", "passenger2"])
async def test_passenger_sees_only_their_own_trips(
    client: AsyncClient, db: AsyncSession, login: Login, username: str
):
    response = await client.get("/api/trips", headers=await login(username))
    assert response.status_code == 200
    expected = await trip_ids(db, username)
    assert len(expected) == 3
    assert [trip["id"] for trip in response.json()] == expected


async def test_passenger_id_in_the_url_changes_nothing(
    client: AsyncClient, db: AsyncSession, login: Login
):
    other = await db.scalar(select(User.id).where(User.username == "passenger2"))
    response = await client.get(
        "/api/trips", params={"passenger_id": other}, headers=await login("passenger1")
    )
    assert [trip["id"] for trip in response.json()] == await trip_ids(db, "passenger1")


async def test_agent_sees_every_car(client: AsyncClient, login: Login):
    response = await client.get("/api/vehicles", headers=await login("amir"))
    assert response.status_code == 200
    assert {car["model"] for car in response.json()} == {"پژو ۲۰۶", "سمند", "تیبا"}


@pytest.mark.parametrize(
    ("username", "path"), [("passenger1", "/api/vehicles"), ("sara", "/api/trips")]
)
async def test_wrong_role_is_rejected(client: AsyncClient, login: Login, username: str, path: str):
    response = await client.get(path, headers=await login(username))
    assert response.status_code == 403
    assert response.json()["code"] == "forbidden"


@pytest.mark.parametrize("path", ["/api/vehicles", "/api/trips"])
async def test_login_is_required(client: AsyncClient, path: str):
    assert (await client.get(path)).status_code == 401
