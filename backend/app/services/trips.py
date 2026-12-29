"""List a passenger's own trips and the cars agents can choose from."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models import Trip, Vehicle


async def list_trips(session: AsyncSession, passenger_id: int) -> Sequence[Trip]:
    """Return the passenger's trips, newest first."""
    trips = await session.scalars(
        select(Trip)
        .where(Trip.passenger_id == passenger_id)
        .options(joinedload(Trip.vehicle))
        .order_by(Trip.ended_at.desc(), Trip.id.desc())
    )
    return trips.all()


async def list_vehicles(session: AsyncSession) -> Sequence[Vehicle]:
    """Return vehicles in a stable order for agent forms."""
    vehicles = await session.scalars(select(Vehicle).order_by(Vehicle.model, Vehicle.id))
    return vehicles.all()
