"""Shared fixtures. Tests send requests to the real app and use a real, separate database.

The database name must end in `_test`, because it is deleted and created again on every run.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings

BACKEND = Path(__file__).resolve().parents[1]


def _test_database_url() -> URL:
    """TEST_DATABASE_URL, or the normal database with `_test` added to its name."""
    override = os.environ.get("TEST_DATABASE_URL")
    if override:
        url = make_url(override)
    else:
        url = make_url(Settings().database_url)
        url = url.set(database=f"{url.database}_test")
    if not (url.database or "").endswith("_test"):
        raise RuntimeError("The test database name must end in _test")
    return url


# Environment variables win over .env. They must be set before the app is imported,
# because app.db.session creates the engine on import.
TEST_URL = _test_database_url()
os.environ.update(
    DATABASE_URL=TEST_URL.render_as_string(hide_password=False),
    SECRET_KEY="only-for-tests-0123456789-abcdefghij",
    JWT_ALGORITHM="HS256",
    ACCESS_TOKEN_EXPIRE_MINUTES="60",
    LLM_MODE="mock",
    LLM_API_KEY="",
    LLM_MOCK_FAIL_AFTER_CHUNKS="",
)

from app.db.base import Base  # noqa: E402
from app.db.session import SessionFactory  # noqa: E402
from app.main import app  # noqa: E402
from migrations.seed import PASSWORD, seed  # noqa: E402

Login = Callable[[str], Awaitable[dict[str, str]]]


async def _recreate_database() -> None:
    connection = await asyncpg.connect(
        host=TEST_URL.host,
        port=TEST_URL.port or 5432,
        user=TEST_URL.username,
        password=TEST_URL.password,
        database="postgres",
    )
    try:
        await connection.execute(f'DROP DATABASE IF EXISTS "{TEST_URL.database}" WITH (FORCE)')
        await connection.execute(f'CREATE DATABASE "{TEST_URL.database}"')
    finally:
        await connection.close()


def create_test_database() -> None:
    """An empty test database with every migration applied."""
    asyncio.run(_recreate_database())
    command.upgrade(Config(BACKEND / "alembic.ini"), "head")


@pytest.fixture(scope="session")
def database() -> None:
    """An empty test database with every migration applied, once per run."""
    try:
        create_test_database()
    except OSError:
        pytest.fail(
            f"PostgreSQL is not running at {TEST_URL.host}:{TEST_URL.port or 5432}. "
            "Start it with: docker compose up -d",
            pytrace=False,
        )


@pytest.fixture
async def db(database: None) -> AsyncIterator[AsyncSession]:
    """Empty tables, and a session of its own to prepare data or check what was saved."""
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with SessionFactory() as session:
        await session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        await session.commit()
        yield session


@pytest.fixture
async def client(db: AsyncSession) -> AsyncIterator[AsyncClient]:
    """Send requests to the app without starting a server."""
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as http:
        yield http


@pytest.fixture
async def seeded(db: AsyncSession) -> None:
    """The accounts, trips and cases of migrations/seed.py."""
    await seed(db)


@pytest.fixture
def login(client: AsyncClient, seeded: None) -> Login:
    """Log in as a seeded user and return the headers for their requests."""

    async def log_in(username: str) -> dict[str, str]:
        response = await client.post(
            "/api/auth/login", json={"username": username, "password": PASSWORD}
        )
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return log_in
