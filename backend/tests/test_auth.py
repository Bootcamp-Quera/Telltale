"""Login, tokens and roles (AUTH-1, AUTH-2)."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from httpx2 import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models import User
from app.models.enums import UserRole
from migrations.seed import PASSWORD
from tests.conftest import Login


def make_token(user_id: int, *, minutes: int = 60, key: str | None = None) -> str:
    payload = {"sub": str(user_id), "exp": datetime.now(UTC) + timedelta(minutes=minutes)}
    secret = key or get_settings().secret_key.get_secret_value()
    return jwt.encode(payload, secret, algorithm="HS256")


async def get_me(client: AsyncClient, token: str):
    return await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})


async def test_login_identifies_the_user(client: AsyncClient, login: Login):
    response = await client.get("/api/auth/me", headers=await login("sara"))
    assert response.status_code == 200
    assert response.json()["username"] == "sara"
    assert response.json()["role"] == "agent"
    assert "password_hash" not in response.json()


async def test_only_a_password_hash_is_stored(db: AsyncSession, seeded: None):
    hashes = (await db.scalars(select(User.password_hash))).all()
    assert all(value.startswith("$argon2") and PASSWORD not in value for value in hashes)
    # The same password gets a different hash for each account.
    assert len(set(hashes)) == len(hashes) == 4


async def test_wrong_password_and_unknown_user_look_the_same(client: AsyncClient, seeded: None):
    wrong = await client.post(
        "/api/auth/login", json={"username": "passenger1", "password": "wrong"}
    )
    unknown = await client.post(
        "/api/auth/login", json={"username": "nobody", "password": PASSWORD}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.json()["code"] == "invalid_credentials"


async def test_request_without_a_token_is_rejected(client: AsyncClient):
    response = await client.get("/api/auth/me")
    assert response.status_code == 401


async def test_expired_token_has_its_own_code(client: AsyncClient, db: AsyncSession, seeded: None):
    user_id = await db.scalar(select(User.id).where(User.username == "passenger1"))
    response = await get_me(client, make_token(user_id, minutes=-1))
    assert response.status_code == 401
    assert response.json()["code"] == "token_expired"


@pytest.mark.parametrize("kind", ["other_key", "unsigned", "garbage"])
async def test_forged_token_is_rejected(
    client: AsyncClient, db: AsyncSession, seeded: None, kind: str
):
    user_id = await db.scalar(select(User.id).where(User.username == "sara"))
    token = {
        "other_key": make_token(user_id, key="another-secret-key-0123456789-abcdef"),
        "unsigned": jwt.encode(
            {"sub": str(user_id), "exp": datetime.now(UTC) + timedelta(hours=1)},
            key=None,
            algorithm="none",
        ),
        "garbage": "not-a-token",
    }[kind]
    # The same user is accepted with a real token, so only the signature is at fault.
    assert (await get_me(client, make_token(user_id))).status_code == 200
    assert (await get_me(client, token)).status_code == 401


async def test_token_of_a_deleted_user_is_rejected(client: AsyncClient, db: AsyncSession):
    user = User(
        username="temporary", display_name="موقت", role=UserRole.AGENT, password_hash="unused"
    )
    db.add(user)
    await db.commit()
    token = create_access_token(user.id)
    assert (await get_me(client, token)).status_code == 200

    await db.delete(user)
    await db.commit()
    assert (await get_me(client, token)).status_code == 401


async def test_role_is_read_from_the_database_on_every_request(
    client: AsyncClient, db: AsyncSession, login: Login
):
    headers = await login("sara")
    assert (await client.get("/api/vehicles", headers=headers)).status_code == 200

    await db.execute(update(User).where(User.username == "sara").values(role=UserRole.PASSENGER))
    await db.commit()
    assert (await client.get("/api/vehicles", headers=headers)).status_code == 403
