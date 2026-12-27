"""Password hashing, and creating and reading JWTs."""

from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash

from app.core.config import get_settings
from app.core.errors import UnauthorizedError

_password_hash = PasswordHash.recommended()
# Checked when the username is unknown, so response time doesn't reveal which accounts exist.
_DUMMY_HASH = _password_hash.hash("no-such-user")


def hash_password(password: str) -> str:
    """Slow on purpose. In async code, run it in a thread."""
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Slow on purpose. In async code, run it in a thread. Pass None for an unknown user."""
    matches = _password_hash.verify(password, password_hash or _DUMMY_HASH)
    return matches and password_hash is not None


def create_access_token(user_id: int) -> str:
    """The role is left out, because every request reads it from the database."""
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
    }
    return jwt.encode(
        payload, settings.secret_key.get_secret_value(), algorithm=settings.jwt_algorithm
    )


def read_access_token(token: str) -> int:
    """Return the user ID, or raise UnauthorizedError."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.secret_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp"]},
        )
        return int(payload["sub"])
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Session expired", code="token_expired") from exc
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise UnauthorizedError("Invalid token") from exc
