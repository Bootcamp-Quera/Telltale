"""Two tracking codes for one physical item (DUP-1 to DUP-4)."""

import asyncio

import pytest
from httpx2 import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DriverReport, HistoryEvent, Item, Reservation
from app.models.enums import EventType, ReservationStatus
from tests.conftest import Login
from tests.helpers import Headers, case_in_progress, driver_report, reserve


async def merge(client: AsyncClient, agent: Headers, item_id: int, duplicate_id: int) -> Response:
    return await client.post(
        f"/api/items/{item_id}/merge", headers=agent, json={"duplicate_item_id": duplicate_id}
    )


async def search(client: AsyncClient, agent: Headers, tracking_code: str) -> dict:
    """The only item found by this code."""
    response = await client.get(
        "/api/items", headers=agent, params={"tracking_code": tracking_code}
    )
    (item,) = response.json()
    return item


def live_reservations():
    return (
        select(Reservation.item_id, Reservation.case_id)
        .where(Reservation.status == ReservationStatus.ACTIVE)
        .order_by(Reservation.item_id)
    )


async def two_cases(client: AsyncClient, login: Login) -> tuple[Headers, Headers, int, int]:
    first, second, sara, amir = [
        await login(name) for name in ("passenger1", "passenger2", "sara", "amir")
    ]
    return (
        sara,
        amir,
        await case_in_progress(client, first, sara),
        await case_in_progress(client, second, amir),
    )


@pytest.mark.parametrize("reserved", [0, 1])
async def test_both_codes_share_one_reservation(
    client: AsyncClient, db: AsyncSession, login: Login, reserved: int
):
    """T7. It makes no difference which of the two codes was reserved."""
    sara, amir, sara_case, amir_case = await two_cases(client, login)
    reports = [(await driver_report(client, agent))[0] for agent in (sara, amir)]
    other_car, _ = await driver_report(client, amir, car=1)
    kept, stale = reports[reserved], reports[1 - reserved]
    assert (await reserve(client, sara, kept["item_id"], sara_case)).status_code == 201

    merged = await merge(client, amir, reports[0]["item_id"], reports[1]["item_id"])
    assert merged.status_code == 200, merged.text

    # A page opened before the merge still sends the old item.
    late = await reserve(client, amir, stale["item_id"], amir_case)
    assert (late.status_code, late.json()["code"]) == (409, "item_merged")
    # So does one that was refreshed.
    fresh = await reserve(client, amir, merged.json()["id"], amir_case)
    assert fresh.status_code == 409
    assert (await db.execute(live_reservations())).all() == [(kept["item_id"], sara_case)]

    # Either code finds the same item, and the other car's item stays separate.
    codes = [report["tracking_code"] for report in reports]
    first, second = [await search(client, amir, code) for code in codes]
    assert first == second == merged.json()
    assert first["status"] == "reserved"
    assert first["reservation"]["case_id"] == sara_case
    assert first["reservation"]["item_tracking_codes"] == codes
    assert [report["tracking_code"] for report in first["reports"]] == codes
    separate = await search(client, amir, other_car["tracking_code"])
    assert (separate["id"], separate["status"]) == (other_car["item_id"], "available")
    assert len(separate["reports"]) == 1
    # The merged item is not listed a second time.
    listed = (await client.get("/api/items", headers=amir)).json()
    assert {item["id"] for item in listed} == {first["id"], separate["id"]}

    rows = (await db.execute(select(DriverReport.item_id).order_by(DriverReport.id))).scalars()
    assert list(rows) == [kept["item_id"], kept["item_id"], other_car["item_id"]]


async def test_merge_is_refused_while_both_are_reserved(
    client: AsyncClient, db: AsyncSession, login: Login
):
    """T8."""
    sara, amir, sara_case, amir_case = await two_cases(client, login)
    first, second = [(await driver_report(client, agent))[0] for agent in (sara, amir)]
    assert (await reserve(client, sara, first["item_id"], sara_case)).status_code == 201
    amir_reservation = await reserve(client, amir, second["item_id"], amir_case)
    assert amir_reservation.status_code == 201

    refused = await merge(client, sara, first["item_id"], second["item_id"])
    assert (refused.status_code, refused.json()["code"]) == (409, "both_items_reserved")
    assert (await db.execute(live_reservations())).all() == [
        (first["item_id"], sara_case),
        (second["item_id"], amir_case),
    ]
    assert await db.scalar(select(func.count(Item.id)).where(Item.merged_into_id.is_not(None))) == 0
    merges = select(func.count(HistoryEvent.id)).where(
        HistoryEvent.event_type == EventType.REPORTS_MERGED
    )
    assert await db.scalar(merges) == 0

    url = f"/api/reservations/{amir_reservation.json()['id']}/cancel"
    reason = {"reason": "همان وسیله است"}
    assert (await client.post(url, headers=sara, json=reason)).status_code == 403
    assert (await client.post(url, headers=amir, json=reason)).status_code == 200
    merged = await merge(client, sara, first["item_id"], second["item_id"])
    assert merged.status_code == 200, merged.text
    assert merged.json()["reservation"]["case_id"] == sara_case
    # The cancelled reservation still names its item, and repeating the cancel is harmless.
    repeated = await client.post(url, headers=amir, json=reason)
    assert repeated.status_code == 200
    assert len(repeated.json()["item_tracking_codes"]) == 2
    assert (await db.execute(live_reservations())).all() == [(first["item_id"], sara_case)]


async def test_history_covers_both_reports(client: AsyncClient, login: Login):
    sara, amir, sara_case, amir_case = await two_cases(client, login)
    first, _ = await driver_report(client, sara)
    second, body = await driver_report(client, amir)
    cancelled = await reserve(client, amir, second["item_id"], amir_case)
    await client.post(
        f"/api/reservations/{cancelled.json()['id']}/cancel", headers=amir, json={"reason": "اشتباه"}
    )
    assert (await merge(client, sara, first["item_id"], second["item_id"])).status_code == 200
    # Correcting the moved report is recorded on the shared item.
    await client.put(
        f"/api/items/reports/{second['id']}",
        headers=amir,
        json={**body, "description": "کیس سرمه‌ای"},
    )

    # An old page still asks for the merged item.
    histories = [
        (await client.get(f"/api/items/{report['item_id']}/history", headers=sara)).json()
        for report in (first, second)
    ]
    assert histories[0] == histories[1]
    assert [
        (event["event_type"], event["actor"]["display_name"], event["report_tracking_code"])
        for event in histories[0]
    ] == [
        ("item_reserved", "امیر", None),
        ("reservation_cancelled", "امیر", None),
        ("reports_merged", "سارا", second["tracking_code"]),
        ("report_updated", "امیر", second["tracking_code"]),
    ]
    matches = [
        (await client.get(f"/api/items/{report['item_id']}/matches", headers=sara)).json()
        for report in (first, second)
    ]
    assert matches[0] == matches[1] != []


async def test_items_from_different_cars_are_not_merged(
    client: AsyncClient, db: AsyncSession, login: Login
):
    sara = await login("sara")
    first, _ = await driver_report(client, sara)
    other_car, _ = await driver_report(client, sara, car=1)

    refused = await merge(client, sara, first["item_id"], other_car["item_id"])
    assert (refused.status_code, refused.json()["code"]) == (409, "different_vehicles")
    assert await db.scalar(select(func.count(Item.id)).where(Item.merged_into_id.is_not(None))) == 0


async def test_opposite_merges_at_once_happen_once(
    client: AsyncClient, db: AsyncSession, login: Login
):
    sara, amir = [await login(name) for name in ("sara", "amir")]
    for _ in range(5):
        first, second = [(await driver_report(client, sara))[0]["item_id"] for _ in range(2)]
        responses = await asyncio.gather(
            merge(client, sara, first, second), merge(client, amir, second, first)
        )
        assert [response.status_code for response in responses] == [200, 200]
        assert responses[0].json() == responses[1].json()
    merges = select(func.count(HistoryEvent.id)).where(
        HistoryEvent.event_type == EventType.REPORTS_MERGED
    )
    assert await db.scalar(merges) == 5


async def test_three_codes_merged_step_by_step_and_at_once(
    client: AsyncClient, db: AsyncSession, login: Login
):
    sara, _, sara_case, _ = await two_cases(client, login)
    a, b, c = [(await driver_report(client, sara))[0]["item_id"] for _ in range(3)]
    assert (await reserve(client, sara, c, sara_case)).status_code == 201

    # b joins a, then both join c, which has the reservation.
    assert (await merge(client, sara, a, b)).status_code == 200
    # b is stale here, and must lead to a.
    assert (await merge(client, sara, c, b)).json()["id"] == c
    await db.commit()
    pointers = (await db.execute(select(Item.id, Item.merged_into_id).order_by(Item.id))).all()
    assert pointers == [(a, c), (b, c), (c, None)]

    # Overlapping merges at once also end with one item.
    d, e, f = [(await driver_report(client, sara))[0]["item_id"] for _ in range(3)]
    responses = await asyncio.gather(
        merge(client, sara, d, e), merge(client, sara, e, f), merge(client, sara, f, d)
    )
    assert [response.status_code for response in responses] == [200, 200, 200]
    await db.commit()
    targets = await db.scalars(select(Item.merged_into_id).where(Item.id.in_([d, e, f])))
    assert sorted(targets, key=lambda value: value or 0) == [None, d, d]


async def test_merge_and_reserve_at_once_leave_one_reservation(
    client: AsyncClient, db: AsyncSession, login: Login
):
    sara, amir, sara_case, amir_case = await two_cases(client, login)
    for _ in range(5):
        first, second = [(await driver_report(client, sara))[0]["item_id"] for _ in range(2)]
        reserved = await reserve(client, sara, first, sara_case)
        merged, late = await asyncio.gather(
            merge(client, sara, first, second), reserve(client, amir, second, amir_case)
        )
        # Whichever took the lock first wins, and the other is refused.
        assert (merged.status_code, late.status_code) in [(200, 409), (409, 201)]
        for response, agent in ((reserved, sara), (late, amir)):
            if response.status_code == 201:
                url = f"/api/reservations/{response.json()['id']}/cancel"
                done = await client.post(url, headers=agent, json={"reason": "پایان تست"})
                assert done.status_code == 200


async def test_merge_is_for_agents_and_real_items(client: AsyncClient, login: Login):
    passenger, sara = [await login(name) for name in ("passenger1", "sara")]
    item_id = (await driver_report(client, sara))[0]["item_id"]
    assert (await merge(client, passenger, item_id, item_id + 1)).status_code == 403
    assert (await merge(client, sara, item_id, 999999)).status_code == 404
    assert (await merge(client, sara, item_id, item_id)).status_code == 422
