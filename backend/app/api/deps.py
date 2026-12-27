"""Shared route dependencies: the session, the current user and role checks."""

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, UnauthorizedError
from app.db.session import SessionFactory, get_session
from app.models import User
from app.models.enums import UserRole
from app.services import auth as auth_service

SessionDep = Annotated[AsyncSession, Depends(get_session)]

_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise UnauthorizedError("Not authenticated")
    # Not SessionDep: that stays open until the response ends, which for a streaming
    # route would hold a connection while waiting for the model.
    async with SessionFactory() as session:
        return await auth_service.get_user_by_token(session, credentials.credentials)


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_passenger(user: CurrentUser) -> User:
    if user.role != UserRole.PASSENGER:
        raise ForbiddenError("Passengers only")
    return user


async def require_agent(user: CurrentUser) -> User:
    if user.role != UserRole.AGENT:
        raise ForbiddenError("Agents only")
    return user


CurrentPassenger = Annotated[User, Depends(require_passenger)]
CurrentAgent = Annotated[User, Depends(require_agent)]
