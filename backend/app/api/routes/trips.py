"""Endpoints for a passenger's trips and the agents' vehicle list."""

from collections.abc import Sequence

from fastapi import APIRouter

from app.api.deps import CurrentAgent, CurrentPassenger, SessionDep
from app.models import Trip, Vehicle
from app.schemas.trip import TripRead, VehicleRead
from app.services import trips as trips_service

router = APIRouter(tags=["trips"])


@router.get("/trips", response_model=list[TripRead])
async def list_my_trips(user: CurrentPassenger, session: SessionDep) -> Sequence[Trip]:
    return await trips_service.list_trips(session, user.id)


@router.get("/vehicles", response_model=list[VehicleRead])
async def list_vehicles(_: CurrentAgent, session: SessionDep) -> Sequence[Vehicle]:
    return await trips_service.list_vehicles(session)
