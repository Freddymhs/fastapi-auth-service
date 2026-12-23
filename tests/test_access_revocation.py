"""A signed token is not enough: the account behind it has to be allowed right now."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from httpx import AsyncClient

from app.config import settings
from tests.conftest import RegisteredUser, bearer, execute_sql

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
ME = "/api/v1/auth/me"


@pytest.fixture
async def admin_token(async_client: AsyncClient, user: RegisteredUser) -> str:
    await execute_sql("UPDATE users SET role = 'admin'")
    response = await async_client.post(
        LOGIN, json={"email": user.email, "password": user.password}
    )
    return str(response.json()["data"]["access_token"])


async def test_disabled_account_loses_access_immediately(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    await execute_sql("UPDATE users SET is_active = false")
    response = await async_client.get(ME, headers=bearer(user.access_token))
    assert response.status_code == 401


async def test_demoted_admin_loses_the_role_immediately(
    admin_client: AsyncClient, admin_token: str
) -> None:
    await execute_sql("UPDATE users SET role = 'user'")
    response = await admin_client.get("/admin", headers=bearer(admin_token))
    assert response.status_code == 403


async def test_deleted_admin_loses_access_immediately(
    admin_client: AsyncClient, admin_token: str
) -> None:
    await execute_sql("DELETE FROM users")
    response = await admin_client.get("/admin", headers=bearer(admin_token))
    assert response.status_code == 401


@pytest.mark.parametrize(
    "broken", [{"exp": None}, {"sub": None}, {"sub": "not-a-uuid"}]
)
@pytest.mark.parametrize("token_type", ["access", "refresh"])
async def test_signed_token_with_missing_or_broken_claims_is_a_401(
    async_client: AsyncClient,
    user: RegisteredUser,
    token_type: str,
    broken: dict[str, str | None],
) -> None:
    expires = datetime.now(UTC) + timedelta(minutes=5)
    claims = {"sub": user.id, "type": token_type, "exp": expires, **broken}
    present = {name: value for name, value in claims.items() if value is not None}
    token = jwt.encode(present, settings.JWT_SECRET_KEY, algorithm="HS256")

    if token_type == "access":
        response = await async_client.get(ME, headers=bearer(token))
    else:
        response = await async_client.post(REFRESH, json={"refresh_token": token})
    assert response.status_code == 401
