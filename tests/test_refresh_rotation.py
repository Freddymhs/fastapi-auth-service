"""Refresh tokens are single use and can be revoked."""

import asyncio

from httpx import AsyncClient, Response
from sqlalchemy import text

from app.core.database import engine
from tests.conftest import RegisteredUser, execute_sql

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"


async def _refresh(client: AsyncClient, token: str) -> Response:
    return await client.post(REFRESH, json={"refresh_token": token})


async def _login(client: AsyncClient, user: RegisteredUser) -> str:
    response = await client.post(
        LOGIN, json={"email": user.email, "password": user.password}
    )
    return str(response.json()["data"]["refresh_token"])


async def test_each_refresh_returns_a_usable_new_token(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    first = await _refresh(async_client, user.refresh_token)
    second = await _refresh(async_client, first.json()["data"]["refresh_token"])
    assert (first.status_code, second.status_code) == (200, 200)


async def test_reusing_a_token_closes_that_session(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    rotated = await _refresh(async_client, user.refresh_token)
    reused = await _refresh(async_client, user.refresh_token)
    # Whoever holds the newest token may be the thief, so it dies too.
    newest = await _refresh(async_client, rotated.json()["data"]["refresh_token"])
    assert (reused.status_code, newest.status_code) == (401, 401)


async def test_reuse_does_not_close_other_sessions(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    other_device = await _login(async_client, user)
    await _refresh(async_client, user.refresh_token)
    await _refresh(async_client, user.refresh_token)
    assert (await _refresh(async_client, other_device)).status_code == 200


async def test_simultaneous_refreshes_only_one_wins(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    responses = await asyncio.gather(
        *[_refresh(async_client, user.refresh_token) for _ in range(5)]
    )
    statuses = sorted(response.status_code for response in responses)
    assert statuses == [200, 401, 401, 401, 401]


async def test_logout_revokes_only_that_session(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    other_device = await _login(async_client, user)
    logged_out = await async_client.post(
        LOGOUT, json={"refresh_token": user.refresh_token}
    )
    assert logged_out.status_code == 204
    assert (await _refresh(async_client, user.refresh_token)).status_code == 401
    assert (await _refresh(async_client, other_device)).status_code == 200


async def test_logout_rejects_garbage(async_client: AsyncClient) -> None:
    response = await async_client.post(LOGOUT, json={"refresh_token": "garbage"})
    assert response.status_code == 401


async def test_login_deletes_the_expired_tokens_of_that_user(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    await execute_sql("UPDATE refresh_tokens SET expires_at = now() - interval '1 day'")
    await _login(async_client, user)
    async with engine.connect() as connection:
        total = await connection.scalar(text("SELECT count(*) FROM refresh_tokens"))
    assert total == 1
