"""Agent endpoints for driver reports and items."""

from fastapi import APIRouter

from app.api.deps import CurrentAgent, SessionDep
from app.models.enums import ItemStatus, ItemType
from app.schemas.event import HistoryEventRead
from app.schemas.item import (
    DriverReportCreate,
    DriverReportRead,
    DriverReportWrite,
    ItemMatchRead,
    ItemMerge,
    ItemRead,
)
from app.services import items as items_service

router = APIRouter(prefix="/items", tags=["items"])


@router.post("/reports", response_model=DriverReportRead, status_code=201)
async def create_driver_report(
    body: DriverReportCreate,
    session: SessionDep,
    agent: CurrentAgent,
) -> DriverReportRead:
    return await items_service.create_driver_report(session, agent, body)


@router.put("/reports/{report_id}", response_model=DriverReportRead)
async def correct_driver_report(
    report_id: int,
    body: DriverReportWrite,
    session: SessionDep,
    agent: CurrentAgent,
) -> DriverReportRead:
    return await items_service.correct_driver_report(
        session,
        agent,
        report_id,
        body,
    )


@router.get("", response_model=list[ItemRead])
async def search_items(
    session: SessionDep,
    agent: CurrentAgent,
    tracking_code: str | None = None,
    vehicle_id: int | None = None,
    item_type: ItemType | None = None,
    status: ItemStatus | None = None,
) -> list[ItemRead]:
    return await items_service.search_items(
        session,
        tracking_code=tracking_code,
        vehicle_id=vehicle_id,
        item_type=item_type,
        status=status,
    )


@router.get("/{item_id}/matches", response_model=list[ItemMatchRead])
async def find_item_matches(
    item_id: int,
    session: SessionDep,
    agent: CurrentAgent,
) -> list[ItemMatchRead]:
    return await items_service.find_item_matches(session, item_id)


@router.post("/{item_id}/merge", response_model=ItemRead)
async def merge_items(
    item_id: int,
    body: ItemMerge,
    session: SessionDep,
    agent: CurrentAgent,
) -> ItemRead:
    return await items_service.merge_items(session, agent, item_id, body.duplicate_item_id)


@router.get("/{item_id}/history", response_model=list[HistoryEventRead])
async def item_history(
    item_id: int,
    session: SessionDep,
    agent: CurrentAgent,
) -> list[HistoryEventRead]:
    return await items_service.list_item_history(session, item_id)
