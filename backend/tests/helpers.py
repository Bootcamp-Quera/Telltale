"""Steps that several tests need before the part they check."""

from uuid import uuid4

from httpx2 import AsyncClient

Headers = dict[str, str]


async def case_in_progress(client: AsyncClient, passenger: Headers, agent: Headers) -> int:
    """A new case of this passenger, accepted by this agent."""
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
    case_id = created.json()["id"]
    requested = await client.post(f"/api/cases/{case_id}/request-agent", headers=passenger)
    assert requested.status_code == 200, requested.text
    claimed = await client.post(f"/api/cases/{case_id}/claim", headers=agent)
    assert claimed.status_code == 200, claimed.text
    return case_id


async def driver_report(client: AsyncClient, agent: Headers) -> tuple[dict, dict]:
    """A new driver report, and the body that would save it again unchanged."""
    vehicles = (await client.get("/api/vehicles", headers=agent)).json()
    body = {
        "vehicle_id": vehicles[0]["id"],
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
