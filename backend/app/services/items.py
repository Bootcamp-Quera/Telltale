
"""Record, search, correct, match and merge driver reports."""

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

import re
from datetime import datetime, timedelta, timezone
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models import Case, DriverReport, HistoryEvent, Item, Reservation, User, Vehicle, Trip
from app.models.enums import EventType, ItemStatus, ItemType, ReservationStatus, MatchReason, SenderType
from app.schemas.item import DriverReportCreate, DriverReportRead, DriverReportWrite, ItemRead, ItemMatchRead
from app.schemas.reservation import ReservationRead

# Matching configuration
MATCH_TIME_WINDOW = timedelta(hours=24)

MATCH_WEIGHTS = {
    MatchReason.SAME_VEHICLE: 40,
    MatchReason.CLOSE_IN_TIME: 30,
    MatchReason.SAME_ITEM_TYPE: 20,
    MatchReason.SIMILAR_DESCRIPTION: 10,
}

DESCRIPTION_SIMILARITY_THRESHOLD = 0.25
MINIMUM_MATCH_SCORE = 40

def normalize_datetime(value: datetime) -> datetime:
    """Normalize datetimes to UTC for safe comparison."""

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def calculate_description_similarity(
    first: str,
    second: str,
) -> float:
    """Calculate token-based Jaccard similarity between two descriptions."""

    first_words = set(re.findall(r"\w+", first.casefold()))
    second_words = set(re.findall(r"\w+", second.casefold()))

    if not first_words or not second_words:
        return 0.0

    intersection = first_words & second_words
    union = first_words | second_words

    return len(intersection) / len(union)


def is_close_in_time(
    trip_started_at: datetime,
    trip_ended_at: datetime,
    found_at: datetime,
) -> bool:
    """Check whether the discovery happened within 24 hours of the trip."""

    start = normalize_datetime(trip_started_at)
    end = normalize_datetime(trip_ended_at)
    found = normalize_datetime(found_at)

    if start <= found <= end:
        return True

    if found < start:
        difference = start - found
    else:
        difference = found - end

    return difference <= MATCH_TIME_WINDOW

async def create_driver_report(
    session: AsyncSession,
    agent: User,
    data: DriverReportCreate,
) -> DriverReport:
    """Create one item and its first driver report, safely handling retries."""

    existing = await session.scalar(
        select(DriverReport)
        .options(joinedload(DriverReport.vehicle))
        .where(
            DriverReport.created_by_id == agent.id,
            DriverReport.client_request_id == data.client_request_id,
        )
    )

    if existing is not None:
        return existing

    vehicle = await session.get(Vehicle, data.vehicle_id)
    if vehicle is None:
        raise NotFoundError("Vehicle not found")

    item = Item()
    session.add(item)

    try:
        await session.flush()

        report = DriverReport(
            item_id=item.id,
            vehicle_id=vehicle.id,
            created_by_id=agent.id,
            client_request_id=data.client_request_id,
            item_type=data.item_type,
            description=data.description,
            found_location=data.found_location,
            found_at=data.found_at,
            private_mark=data.private_mark,
            vehicle=vehicle,
        )
        session.add(report)

        await session.flush()
        await session.refresh(report, attribute_names=["tracking_code"])
        await session.commit()

        return report

    except IntegrityError:
        await session.rollback()

        existing = await session.scalar(
            select(DriverReport)
            .options(joinedload(DriverReport.vehicle))
            .where(
                DriverReport.created_by_id == agent.id,
                DriverReport.client_request_id == data.client_request_id,
            )
        )

        if existing is not None:
            return existing

        raise

async def correct_driver_report(
    session: AsyncSession,
    agent: User,
    report_id: int,
    data: DriverReportWrite,
) -> DriverReport:
    """Correct a driver report and record who did it. Saving without a change does nothing."""

    # Corrections of one item take turns, so a repeated one finds nothing left to change.
    while True:
        item_id = await session.scalar(
            select(DriverReport.item_id).where(DriverReport.id == report_id)
        )
        if item_id is None:
            raise NotFoundError("Driver report not found")
        await session.scalar(select(Item).where(Item.id == item_id).with_for_update())
        report = await session.scalar(
            select(DriverReport)
            .options(joinedload(DriverReport.vehicle))
            .where(DriverReport.id == report_id)
        )
        if report.item_id == item_id:
            break
        # A merge moved the report while this waited. Lock its new item instead.
        await session.rollback()

    vehicle = await session.get(Vehicle, data.vehicle_id)

    if vehicle is None:
        raise NotFoundError("Vehicle not found")

    changes = data.model_dump()
    if all(getattr(report, field) == value for field, value in changes.items()):
        return report

    report.vehicle = vehicle
    report.item_type = data.item_type
    report.description = data.description
    report.found_location = data.found_location
    report.found_at = data.found_at
    report.private_mark = data.private_mark
    session.add(
        HistoryEvent(
            event_type=EventType.REPORT_UPDATED,
            actor_id=agent.id,
            item_id=report.item_id,
            report_id=report.id,
        )
    )

    await session.commit()
    await session.refresh(report, attribute_names=["tracking_code"])

    return report

async def merge_items(
    session: AsyncSession,
    agent: User,
    item_id: int,
    duplicate_item_id: int,
) -> ItemRead:
    """Join two items that an agent confirmed are one object. Repeating it does nothing.

    The item with a reservation is kept, so no reservation has to move.
    """

    if item_id == duplicate_item_id:
        raise ValidationError("An item can't be merged with itself")

    first, second = await _lock_current_items(session, item_id, duplicate_item_id)
    if first.id != second.id:
        reports = list(
            await session.scalars(
                select(DriverReport)
                .where(DriverReport.item_id.in_([first.id, second.id]))
                .order_by(DriverReport.id)
            )
        )
        if len({report.vehicle_id for report in reports}) > 1:
            raise ConflictError("The reports name different cars", code="different_vehicles")

        claimed = set(
            await session.scalars(
                select(Reservation.item_id).where(
                    Reservation.item_id.in_([first.id, second.id]),
                    Reservation.status.in_(
                        [ReservationStatus.ACTIVE, ReservationStatus.DELIVERED]
                    ),
                )
            )
        )
        if len(claimed) > 1:
            raise ConflictError(
                "Both items are reserved. Cancel one reservation first",
                code="both_items_reserved",
            )

        kept_id = claimed.pop() if claimed else min(first.id, second.id)
        duplicate_id = second.id if kept_id == first.id else first.id
        for report in reports:
            if report.item_id == duplicate_id:
                report.item_id = kept_id
                session.add(
                    HistoryEvent(
                        event_type=EventType.REPORTS_MERGED,
                        actor_id=agent.id,
                        item_id=kept_id,
                        report_id=report.id,
                    )
                )
        # Items merged into the duplicate earlier follow it, so one step always reaches the end.
        await session.execute(
            update(Item)
            .where(or_(Item.id == duplicate_id, Item.merged_into_id == duplicate_id))
            .values(merged_into_id=kept_id)
        )
        await session.commit()
    else:
        kept_id = first.id

    (item,) = await search_items(session, item_id=kept_id)
    return item


async def _lock_current_items(session: AsyncSession, *item_ids: int) -> list[Item]:
    """Lock the items these IDs lead to now, following merges. Call it before other changes."""

    while True:
        current_ids = [await _current_item_id(session, item_id) for item_id in item_ids]
        # Always in ID order, so two merges can't each hold what the other waits for.
        locked = {
            item.id: item
            for item in await session.scalars(
                select(Item)
                .where(Item.id.in_(current_ids))
                .order_by(Item.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        }
        if all(item.merged_into_id is None for item in locked.values()):
            return [locked[current_id] for current_id in current_ids]
        # Another merge finished while this waited. Release the locks and look again.
        await session.rollback()


async def _current_item_id(session: AsyncSession, item_id: int) -> int:
    """This item, or the one it was merged into, so pages opened before a merge still work."""

    current_id = await session.scalar(
        select(func.coalesce(Item.merged_into_id, Item.id)).where(Item.id == item_id)
    )
    if current_id is None:
        raise NotFoundError("Item not found")
    return current_id


async def list_item_history(session: AsyncSession, item_id: int) -> list[HistoryEvent]:
    """Everything that happened to an item and its merged duplicates, oldest first."""

    current_id = await _current_item_id(session, item_id)
    # Events stay on the item they were recorded for, so history is never rewritten.
    item_ids = select(Item.id).where(or_(Item.id == current_id, Item.merged_into_id == current_id))

    events = await session.scalars(
        select(HistoryEvent)
        .options(
            joinedload(HistoryEvent.actor),
            joinedload(HistoryEvent.target_user),
            joinedload(HistoryEvent.report),
            joinedload(HistoryEvent.case),
        )
        .where(HistoryEvent.item_id.in_(item_ids))
        .order_by(HistoryEvent.id)
    )
    return list(events)


async def count_item_changes(session: AsyncSession) -> int:
    """A number that goes up whenever an item changes.

    Both tables only grow. The highest ID would not do: a lower ID can commit later.
    """

    events = select(func.count(HistoryEvent.id)).where(HistoryEvent.item_id.is_not(None))
    reports = select(func.count(DriverReport.id))
    return await session.scalar(select(events.scalar_subquery() + reports.scalar_subquery()))


async def search_items(
    session: AsyncSession,
    tracking_code: str | None = None,
    vehicle_id: int | None = None,
    item_type: ItemType | None = None,
    status: ItemStatus | None = None,
    item_id: int | None = None,
) -> list[ItemRead]:
    """Search found items using their reports and reservation status."""

    query = (
        select(Item, Reservation, Case)
        .outerjoin(
            Reservation,
            and_(
                Reservation.item_id == Item.id,
                Reservation.status.in_(
                    [
                        ReservationStatus.ACTIVE,
                        ReservationStatus.DELIVERED,
                    ]
                ),
            ),
        )
        .outerjoin(Case, Case.id == Reservation.case_id)
        .options(
            selectinload(Item.reports).joinedload(DriverReport.vehicle)
        )
        # A merged item has no reports left. Its codes find the item it was merged into.
        .where(Item.merged_into_id.is_(None))
    )

    if item_id is not None:
        query = query.where(Item.id == item_id)

    if tracking_code:
        query = query.where(
            exists(
                select(DriverReport.id).where(
                    DriverReport.item_id == Item.id,
                    DriverReport.tracking_code == tracking_code,
                )
            )
        )

    if vehicle_id is not None:
        query = query.where(
            exists(
                select(DriverReport.id).where(
                    DriverReport.item_id == Item.id,
                    DriverReport.vehicle_id == vehicle_id,
                )
            )
        )

    if item_type is not None:
        query = query.where(
            exists(
                select(DriverReport.id).where(
                    DriverReport.item_id == Item.id,
                    DriverReport.item_type == item_type,
                )
            )
        )

    if status == ItemStatus.AVAILABLE:
        query = query.where(Reservation.id.is_(None))

    elif status == ItemStatus.RESERVED:
        query = query.where(
            Reservation.status == ReservationStatus.ACTIVE
        )

    elif status == ItemStatus.DELIVERED:
        query = query.where(
            Reservation.status == ReservationStatus.DELIVERED
        )

    query = query.order_by(Item.id.desc())

    result = await session.execute(query)
    rows = result.unique().all()

    items = []

    for item, reservation, case in rows:
        item_status = ItemStatus.AVAILABLE
        reservation_read = None

        if reservation is not None:
            if reservation.status == ReservationStatus.DELIVERED:
                item_status = ItemStatus.DELIVERED
            else:
                item_status = ItemStatus.RESERVED

            reservation_read = ReservationRead.model_validate(
                {
                    "id": reservation.id,
                    "item_id": reservation.item_id,
                    "case_id": reservation.case_id,
                    "case_tracking_code": case.tracking_code,
                    "item_tracking_codes": [
                        report.tracking_code
                        for report in item.reports
                    ],
                    "status": reservation.status,
                    "created_at": reservation.created_at,
                }
            )

        items.append(
            ItemRead(
                id=item.id,
                status=item_status,
                reservation=reservation_read,
                reports=[
                    DriverReportRead.model_validate(report)
                    for report in item.reports
                ],
            )
        )

    return items


async def find_item_matches(
    session: AsyncSession,
    item_id: int,
) -> list[ItemMatchRead]:
    """Find and rank passenger cases that may match a found item."""

    item = await session.scalar(
        select(Item)
        .options(selectinload(Item.reports))
        .where(Item.id == await _current_item_id(session, item_id))
    )

    if item is None:
        raise NotFoundError("Item not found")

    if not item.reports:
        return []

    cases = await session.scalars(
        select(Case)
        .options(
            joinedload(Case.trip).joinedload(Trip.vehicle),
            joinedload(Case.assignee),
            selectinload(Case.messages),
        )
        .order_by(Case.id.desc())
    )

    matches = []

    for case in cases:
        passenger_messages = [
            message
            for message in case.messages
            if message.sender_type == SenderType.PASSENGER
        ]

        if not passenger_messages:
            continue

        best_match = None

        for report in item.reports:
            for message in passenger_messages:
                reasons = []

                if report.vehicle_id == case.trip.vehicle_id:
                    reasons.append(MatchReason.SAME_VEHICLE)

                if is_close_in_time(
                    case.trip.started_at,
                    case.trip.ended_at,
                    report.found_at,
                ):
                    reasons.append(MatchReason.CLOSE_IN_TIME)

                if report.item_type == case.item_type:
                    reasons.append(MatchReason.SAME_ITEM_TYPE)

                similarity = calculate_description_similarity(
                    report.description,
                    message.body,
                )

                if similarity >= DESCRIPTION_SIMILARITY_THRESHOLD:
                    reasons.append(MatchReason.SIMILAR_DESCRIPTION)

                score = sum(MATCH_WEIGHTS[reason] for reason in reasons)

                if score >= MINIMUM_MATCH_SCORE and (
                    best_match is None or score > best_match[0]
                ):
                    best_match = (score, message.body, reasons)

        if best_match is not None:
            score, description, reasons = best_match

            matches.append(
                (
                    score,
                    ItemMatchRead(
                        case=case,
                        description=description,
                        reasons=reasons,
                    ),
                )
            )

    matches.sort(key=lambda match: match[0], reverse=True)

    return [match[1] for match in matches]
