from typing import Any
from uuid import UUID

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.database import async_session_factory
from app.core.decorators import PUBLIC_ROUTE_KEY
from app.core.exceptions import DomainError
from app.core.security import decode_token, token_user_id
from app.repositories.user import UserRepository

bearer_scheme = HTTPBearer(auto_error=False)


class AuthError(DomainError):
    def __init__(self, message: str = "Not authenticated") -> None:
        super().__init__("AUTH_ERROR", message, 401)


class ForbiddenError(DomainError):
    def __init__(self, message: str = "Insufficient permissions") -> None:
        super().__init__("FORBIDDEN", message, 403)


class CurrentUser:
    def __init__(self, user_id: str, role: str) -> None:
        self.user_id = user_id
        self.role = role

    @property
    def uuid(self) -> UUID:
        return UUID(self.user_id)


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),  # noqa: B008
) -> CurrentUser | None:
    endpoint = request.scope.get("endpoint")
    if endpoint and getattr(endpoint, PUBLIC_ROUTE_KEY, False):
        return None

    if credentials is None:
        raise AuthError()

    try:
        payload = decode_token(credentials.credentials)
        user_id = token_user_id(payload)
    except jwt.ExpiredSignatureError as err:
        raise AuthError("Token expired") from err
    except jwt.InvalidTokenError as err:
        raise AuthError("Invalid token") from err

    if payload.get("type") != "access":
        raise AuthError("Invalid token type")

    # Role and status come from the database, so demoting or disabling an account
    # takes effect on the next request instead of when the token expires.
    # The session is closed right here: held until the end of the request, every slow
    # endpoint would keep a connection and the pool would run out.
    async with async_session_factory() as session:
        user = await UserRepository(session).get(user_id)
    if user is None or not user.is_active:
        raise AuthError("Invalid token")

    return CurrentUser(user_id=str(user.id), role=str(user.role))


def require_roles(*allowed_roles: str) -> Any:
    async def guard(
        current_user: CurrentUser | None = Depends(get_current_user),  # noqa: B008
    ) -> CurrentUser:
        if current_user is None:
            raise AuthError()
        if current_user.role not in allowed_roles:
            raise ForbiddenError(
                f"Role '{current_user.role}' not in {list(allowed_roles)}"
            )
        return current_user

    return Depends(guard)
