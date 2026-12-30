"""Driver report corrections and the history of an item."""

import asyncio

from httpx2 import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import HistoryEvent
from app.models.enums import EventType
from tests.conftest import Login
from tests.helpers import case_in_progress, driver_report, reserve


async def test_correction_is_recorded_with_agent_and_report(
    client: AsyncClient, db: AsyncSession, login: Login
):
    sara, amir = [await login(name) for name in ("sara", "amir")]
    report, body = await driver_report(client, sara)

    corrected = await client.put(
        f"/api/items/reports/{report['id']}",
        headers=amir,
        json={**body, "description": "کیس سرمه‌ای"},
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["description"] == "کیس سرمه‌ای"

    response = await client.get(f"/api/items/{report['item_id']}/history", headers=sara)
    assert response.status_code == 200, response.text
    (event,) = response.json()
    assert event["event_type"] == "report_updated"
    assert event["actor"]["display_name"] == "امیر"
    assert event["report_tracking_code"] == report["tracking_code"]
    assert event["created_at"]

    saved = (await db.scalars(select(HistoryEvent).where(HistoryEvent.item_id.is_not(None)))).all()
    assert [(row.event_type, row.report_id) for row in saved] == [
        (EventType.REPORT_UPDATED, report["id"])
    ]


async def test_saving_without_a_change_is_not_recorded(client: AsyncClient, login: Login):
    sara = await login("sara")
    report, body = await driver_report(client, sara)
    url = f"/api/items/reports/{report['id']}"
    history_url = f"/api/items/{report['item_id']}/history"

    unchanged = await client.put(url, headers=sara, json=body)
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json() == report
    assert (await client.get(history_url, headers=sara)).json() == []

    # The same correction sent twice at once, as after a lost response or a double click.
    change = {**body, "description": "کیس سرمه‌ای"}
    responses = await asyncio.gather(*(client.put(url, headers=sara, json=change) for _ in range(2)))
    assert [response.status_code for response in responses] == [200, 200]
    assert len((await client.get(history_url, headers=sara)).json()) == 1


async def test_item_history_covers_every_case_that_reserved_it(client: AsyncClient, login: Login):
    first, second, sara, amir = [
        await login(name) for name in ("passenger1", "passenger2", "sara", "amir")
    ]
    sara_case = await case_in_progress(client, first, sara)
    amir_case = await case_in_progress(client, second, amir)
    report, _ = await driver_report(client, sara)
    item_id = report["item_id"]

    reservation = (await reserve(client, sara, item_id, sara_case, "رنگ یکسان")).json()["id"]
    cancelled = await client.post(
        f"/api/reservations/{reservation}/cancel", headers=sara, json={"reason": "نشانه فرق دارد"}
    )
    assert cancelled.status_code == 200, cancelled.text
    reservation = (await reserve(client, amir, item_id, amir_case, "نشانه درست بود")).json()["id"]
    delivered = await client.post(f"/api/reservations/{reservation}/deliver", headers=amir)
    assert delivered.status_code == 200, delivered.text

    history = (await client.get(f"/api/items/{item_id}/history", headers=sara)).json()
    assert [
        (event["event_type"], event["actor"]["display_name"], event["case_id"], event["reason"])
        for event in history
    ] == [
        ("item_reserved", "سارا", sara_case, "رنگ یکسان"),
        ("reservation_cancelled", "سارا", sara_case, "نشانه فرق دارد"),
        ("item_reserved", "امیر", amir_case, "نشانه درست بود"),
        ("item_delivered", "امیر", amir_case, None),
    ]
    sara_code = (await client.get(f"/api/cases/{sara_case}/agent", headers=sara)).json()[
        "tracking_code"
    ]
    assert history[0]["case_tracking_code"] == sara_code


async def test_browser_on_another_address_may_correct_a_report(client: AsyncClient):
    """The browser asks first, and refuses to send a method that isn't allowed."""
    response = await client.options(
        "/api/items/reports/1",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "PUT"},
    )
    assert response.status_code == 200, response.text


async def test_item_history_is_for_agents_only(client: AsyncClient, login: Login):
    passenger, sara = [await login(name) for name in ("passenger1", "sara")]
    report, _ = await driver_report(client, sara)

    denied = await client.get(f"/api/items/{report['item_id']}/history", headers=passenger)
    assert denied.status_code == 403
    missing = await client.get("/api/items/999999/history", headers=sara)
    assert missing.status_code == 404
