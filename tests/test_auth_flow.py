"""Current behaviour of the login module, pinned so a regression cannot go unnoticed."""

import base64
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.config import settings
from app.core.database import engine
from tests.conftest import RegisteredUser, bearer, execute_sql

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
ME = "/api/v1/auth/me"


def _claims(user: RegisteredUser, **overrides: Any) -> dict[str, Any]:
    expires = datetime.now(UTC) + timedelta(minutes=5)
    return {"sub": user.id, "type": "access", "exp": expires, **overrides}


def _sign(claims: dict[str, Any], key: str = settings.JWT_SECRET_KEY) -> str:
    return jwt.encode(claims, key, algorithm="HS256")


async def test_register_never_returns_or_stores_the_plain_password(
    async_client: AsyncClient,
) -> None:
    response = await async_client.post(
        REGISTER, json={"email": "new@example.com", "password": "Correct-Horse-1"}
    )

    async with engine.connect() as connection:
        stored = await connection.scalar(text("SELECT hashed_password FROM users"))
    assert response.status_code == 201
    assert "password" not in response.text
    assert str(stored).startswith("$2b$12$")


async def test_register_rejects_a_duplicate_email(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    response = await async_client.post(
        REGISTER, json={"email": user.email, "password": "Another-Pass-1"}
    )
    assert response.status_code == 400


async def test_me_returns_the_owner_of_the_token(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    response = await async_client.get(ME, headers=bearer(user.access_token))
    assert response.status_code == 200
    assert response.json()["data"]["email"] == user.email


async def test_login_rejects_a_wrong_password(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    response = await async_client.post(
        LOGIN, json={"email": user.email, "password": "wrong"}
    )
    assert response.status_code == 401


async def test_login_rejects_a_disabled_account(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    await execute_sql("UPDATE users SET is_active = false")
    response = await async_client.post(
        LOGIN, json={"email": user.email, "password": user.password}
    )
    assert response.status_code == 401


async def test_me_requires_a_token(async_client: AsyncClient) -> None:
    assert (await async_client.get(ME)).status_code == 401


async def test_me_rejects_a_token_signed_with_another_key(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    token = _sign(_claims(user), key="another-key-" * 4)
    assert (await async_client.get(ME, headers=bearer(token))).status_code == 401


async def test_me_rejects_an_expired_token(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    token = _sign(_claims(user, exp=datetime.now(UTC) - timedelta(minutes=1)))
    assert (await async_client.get(ME, headers=bearer(token))).status_code == 401


async def test_me_rejects_an_unsigned_token(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    expires = int((datetime.now(UTC) + timedelta(minutes=5)).timestamp())
    parts = ({"alg": "none", "typ": "JWT"}, _claims(user, exp=expires))
    encoded = [
        base64.urlsafe_b64encode(json.dumps(part).encode()).rstrip(b"=").decode()
        for part in parts
    ]
    token = f"{encoded[0]}.{encoded[1]}."
    assert (await async_client.get(ME, headers=bearer(token))).status_code == 401


async def test_token_types_are_not_interchangeable(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    as_access = await async_client.get(ME, headers=bearer(user.refresh_token))
    as_refresh = await async_client.post(
        REFRESH, json={"refresh_token": user.access_token}
    )
    assert as_access.status_code == 401
    assert as_refresh.status_code == 401


async def test_refresh_returns_a_working_access_token(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    refreshed = await async_client.post(
        REFRESH, json={"refresh_token": user.refresh_token}
    )
    token = refreshed.json()["data"]["access_token"]
    assert (await async_client.get(ME, headers=bearer(token))).status_code == 200


@pytest.mark.parametrize(("role", "expected"), [("admin", 200), ("user", 403)])
async def test_require_roles_only_lets_the_allowed_role_in(
    async_client: AsyncClient,
    admin_client: AsyncClient,
    user: RegisteredUser,
    role: str,
    expected: int,
) -> None:
    await execute_sql(f"UPDATE users SET role = '{role}'")
    logged_in = await async_client.post(
        LOGIN, json={"email": user.email, "password": user.password}
    )
    token = logged_in.json()["data"]["access_token"]

    response = await admin_client.get("/admin", headers=bearer(token))
    assert response.status_code == expected
