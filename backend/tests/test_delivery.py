"""A delivery is saved completely or not at all, and only once (CON-3, CON-4, RES-7)."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager

import asyncpg
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import event

from app.db.session import engine
from app.main import app
from tests.conftest import Login
from tests.helpers import Headers, case_in_progress, driver_report, reserve

KILL_THIS_CONNECTION = "SELECT pg_terminate_backend(pg_backend_pid())"


async def reserved_item(
    client: AsyncClient, passenger: Headers, agent: Headers
) -> tuple[int, int]:
    """A case with a reserved item: the reservation and case IDs."""
    case_id = await case_in_progress(client, passenger, agent)
    report, _ = await driver_report(client, agent)
    reserved = await reserve(client, agent, report["item_id"], case_id)
    assert reserved.status_code == 201, reserved.text
    return reserved.json()["id"], case_id


async def saved_state(reservation_id: int, case_id: int) -> dict:
    """What is really in the database, read through a new connection outside the app."""
    connection = await asyncpg.connect(
        engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
    )
    try:
        row = await connection.fetchrow(
            """
            SELECT r.status AS reservation, c.status AS "case", c.closed_at, c.version,
                (SELECT count(*) FROM history_events
                 WHERE reservation_id = r.id AND event_type = 'item_delivered') AS deliveries,
                (SELECT count(*) FROM messages WHERE case_id = c.id) AS messages
            FROM reservations r JOIN cases c ON c.id = r.case_id
            WHERE r.id = $1 AND c.id = $2
            """,
            reservation_id,
            case_id,
        )
        return dict(row)
    finally:
        await connection.close()


def assert_delivered_once(before: dict, after: dict) -> None:
    assert (after["reservation"], after["case"]) == ("delivered", "closed")
    assert after["closed_at"] is not None
    assert after["deliveries"] == 1
    assert after["messages"] == before["messages"] + 1


@contextmanager
def connection_dies_at(step: str) -> Iterator[list[str]]:
    """PostgreSQL drops the connection in place of this write, as in a crash.

    Yields the writes that were sent before it."""
    writes: list[str] = []
    died = False

    def before_statement(connection, cursor, statement, parameters, context, executemany):
        nonlocal died
        if died or not statement.startswith(("INSERT", "UPDATE")):
            return statement, parameters
        if statement.startswith(step):
            died = True
            return KILL_THIS_CONNECTION, ()
        writes.append(statement)
        return statement, parameters

    def before_commit(connection):
        nonlocal died
        if step == "COMMIT" and writes and not died:
            died = True
            connection.exec_driver_sql(KILL_THIS_CONNECTION)

    target = engine.sync_engine
    event.listen(target, "before_cursor_execute", before_statement, retval=True)
    event.listen(target, "commit", before_commit)
    try:
        yield writes
    finally:
        event.remove(target, "before_cursor_execute", before_statement)
        event.remove(target, "commit", before_commit)
    assert died, f"The delivery never reached {step}"


@pytest.mark.parametrize(
    "step",
    [
        "UPDATE reservations",
        "UPDATE cases",
        "INSERT INTO history_events",
        "INSERT INTO messages",
        "COMMIT",
    ],
)
async def test_failed_delivery_leaves_nothing_behind(client: AsyncClient, login: Login, step: str):
    passenger, sara = await login("passenger1"), await login("sara")
    reservation_id, case_id = await reserved_item(client, passenger, sara)
    before = await saved_state(reservation_id, case_id)
    assert (before["reservation"], before["case"]) == ("active", "in_progress")
    url = f"/api/reservations/{reservation_id}/deliver"

    # Answer 500 like the real server, instead of raising the error in the test.
    transport = ASGITransport(app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as failing_client:
        with connection_dies_at(step) as writes:
            failed = await failing_client.post(url, headers=sara)

    assert failed.status_code == 500
    if step == "COMMIT":
        assert len(writes) == 4  # everything was written, only the commit is missing
    assert await saved_state(reservation_id, case_id) == before

    # The agent can simply try again.
    retried = await client.post(url, headers=sara)
    assert retried.status_code == 200, retried.text
    assert_delivered_once(before, await saved_state(reservation_id, case_id))


async def test_repeating_a_delivery_after_a_lost_response(client: AsyncClient, login: Login):
    passenger, sara = await login("passenger1"), await login("sara")
    reservation_id, case_id = await reserved_item(client, passenger, sara)
    before = await saved_state(reservation_id, case_id)
    url = f"/api/reservations/{reservation_id}/deliver"

    async def app_with_lost_response(scope, receive, send):
        async def lose(message):
            pass

        await app(scope, receive, lose)
        raise ConnectionError("The response never arrived")

    transport = ASGITransport(app_with_lost_response)
    async with AsyncClient(transport=transport, base_url="http://test") as unlucky_client:
        with pytest.raises(ConnectionError):
            await unlucky_client.post(url, headers=sara)

    delivered = await saved_state(reservation_id, case_id)
    assert_delivered_once(before, delivered)

    repeated = await client.post(url, headers=sara)
    assert repeated.status_code == 200, repeated.text
    assert (repeated.json()["id"], repeated.json()["status"]) == (reservation_id, "delivered")
    assert await saved_state(reservation_id, case_id) == delivered


async def test_double_click_delivers_once(client: AsyncClient, login: Login):
    passenger, sara = await login("passenger1"), await login("sara")
    reservation_id, case_id = await reserved_item(client, passenger, sara)
    before = await saved_state(reservation_id, case_id)

    clicks = await asyncio.gather(
        *(client.post(f"/api/reservations/{reservation_id}/deliver", headers=sara) for _ in range(2))
    )

    assert [click.status_code for click in clicks] == [200, 200]
    assert_delivered_once(before, await saved_state(reservation_id, case_id))
