"""Case queues and requests with values the database cannot hold."""

from uuid import uuid4

import pytest
from httpx2 import AsyncClient

from tests.conftest import Login
from tests.helpers import case_in_progress, new_case


@pytest.mark.parametrize(
    ("search", "found"), [("%", False), ("_", False), ("code", True), (" code ", True)]
)
async def test_search_matches_the_tracking_code_literally(
    client: AsyncClient, login: Login, search: str, found: bool
):
    passenger, sara = [await login(name) for name in ("passenger1", "sara")]
    case_id = await case_in_progress(client, passenger, sara)

    response = await client.get(
        "/api/cases/queues/mine",
        headers=sara,
        params={"tracking_code": search.replace("code", f"c-{case_id}")},
    )

    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == ([case_id] if found else [])


async def test_values_the_database_cannot_hold_are_rejected(client: AsyncClient, login: Login):
    passenger = await login("passenger1")
    case_id = (await new_case(client, passenger))["id"]

    text = await client.post(
        f"/api/cases/{case_id}/messages",
        headers=passenger,
        json={"body": "a\x00b", "client_message_id": str(uuid4())},
    )
    number = await client.get("/api/cases/99999999999999", headers=passenger)

    assert (text.status_code, text.json()["code"]) == (422, "validation_error")
    assert (number.status_code, number.json()["code"]) == (422, "validation_error")
