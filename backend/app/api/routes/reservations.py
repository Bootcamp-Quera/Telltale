"""Agent endpoints for reserving and cancelling found items."""

from fastapi import APIRouter

from app.api.deps import CurrentAgent, SessionDep
from app.schemas.reservation import (
    ReservationCancel,
    ReservationCreate,
    ReservationRead,
)
from app.services import reservations as reservations_service

router = APIRouter(prefix="/reservations", tags=["reservations"])


@router.post("", response_model=ReservationRead, status_code=201)
async def reserve_item(
    body: ReservationCreate,
    session: SessionDep,
    agent: CurrentAgent,
) -> ReservationRead:
    return await reservations_service.reserve_item(session, agent, body)


@router.post("/{reservation_id}/cancel", response_model=ReservationRead)
async def cancel_reservation(
    reservation_id: int,
    body: ReservationCancel,
    session: SessionDep,
    agent: CurrentAgent,
) -> ReservationRead:
    return await reservations_service.cancel_reservation(
        session,
        agent,
        reservation_id,
        body.reason,
    )


@router.post("/{reservation_id}/deliver", response_model=ReservationRead)
async def deliver_reservation(
    reservation_id: int,
    session: SessionDep,
    agent: CurrentAgent,
) -> ReservationRead:
    return await reservations_service.deliver_reservation(
        session,
        agent,
        reservation_id,
    )
