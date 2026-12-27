"""Log in, and find the user a token belongs to."""

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import UnauthorizedError
from app.core.security import create_access_token, read_access_token, verify_password
from app.models import User


async def login(session: AsyncSession, username: str, password: str) -> str:
    """Return an access token. The error is the same for a wrong username or password."""
    user = await session.scalar(select(User).where(User.username == username))
    valid = await asyncio.to_thread(verify_password, password, user.password_hash if user else None)
    if user is None or not valid:
        raise UnauthorizedError("Wrong username or password", code="invalid_credentials")
    return create_access_token(user.id)


async def get_user_by_token(session: AsyncSession, token: str) -> User:
    user = await session.get(User, read_access_token(token))
    if user is None:
        raise UnauthorizedError("Invalid token")
    return user
