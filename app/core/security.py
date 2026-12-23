import secrets
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Any
from uuid import UUID

import bcrypt
import jwt

from app.config import settings

# bcrypt ignores (old versions) or refuses (5.x) anything past this length.
BCRYPT_MAX_BYTES = 72


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


@cache
def _decoy_hash() -> str:
    return hash_password(secrets.token_hex(16))


def verify_password(plain: str, hashed: str | None) -> bool:
    """Pass `hashed=None` for an unknown user: it takes as long as a real check.

    CPU-bound (hundreds of ms): call it through a thread from async code.
    """
    encoded = plain.encode()
    if len(encoded) > BCRYPT_MAX_BYTES:
        return False
    matches = bcrypt.checkpw(encoded, (hashed or _decoy_hash()).encode())
    return matches and hashed is not None


def create_access_token(subject: str, extra: dict[str, Any] | None = None) -> str:
    expire = datetime.now(UTC) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload: dict[str, Any] = {
        "sub": subject,
        "exp": expire,
        "type": "access",
    }
    if extra:
        payload.update(extra)
    return jwt.encode(
        payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )


def refresh_token_expiry() -> datetime:
    return datetime.now(UTC) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)


def create_refresh_token(subject: str, *, token_id: UUID, expires_at: datetime) -> str:
    payload: dict[str, Any] = {
        "sub": subject,
        "jti": str(token_id),
        "exp": expires_at,
        "type": "refresh",
    }
    return jwt.encode(
        payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )


def decode_token(token: str) -> dict[str, Any]:
    return jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
        options={"require": ["exp", "sub", "type"]},
    )


def _uuid_claim(payload: dict[str, Any], claim: str) -> UUID:
    try:
        return UUID(payload[claim])
    except (KeyError, ValueError) as err:
        raise jwt.InvalidTokenError(f"Claim {claim} is not a UUID") from err


def token_user_id(payload: dict[str, Any]) -> UUID:
    return _uuid_claim(payload, "sub")


def refresh_token_id(payload: dict[str, Any]) -> UUID:
    return _uuid_claim(payload, "jti")
