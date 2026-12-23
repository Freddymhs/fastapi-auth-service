"""Password handling: accepted range, no user enumeration, no blocked event loop."""

import asyncio
import statistics
import time

import pytest
from httpx import AsyncClient

from tests.conftest import RegisteredUser

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
TICK_SECONDS = 0.005
MAX_PAUSE_SECONDS = 0.1


async def _register(client: AsyncClient, password: str) -> int:
    response = await client.post(
        REGISTER, json={"email": "new@example.com", "password": password}
    )
    return response.status_code


async def _login_seconds(client: AsyncClient, email: str) -> float:
    started = time.perf_counter()
    response = await client.post(
        LOGIN, json={"email": email, "password": "wrong-password"}
    )
    assert response.status_code == 401
    return time.perf_counter() - started


@pytest.mark.parametrize("password", ["", "1", "1234567", "a" * 73, "ñ" * 37])
async def test_register_rejects_a_password_out_of_range(
    async_client: AsyncClient, password: str
) -> None:
    assert await _register(async_client, password) == 422


@pytest.mark.parametrize("password", ["12345678", "a" * 72, "ñ" * 36])
async def test_register_accepts_the_edges_of_the_range(
    async_client: AsyncClient, password: str
) -> None:
    assert await _register(async_client, password) == 201


async def test_login_with_an_oversized_password_is_a_plain_401(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    for email in (user.email, "nobody@example.com"):
        response = await async_client.post(
            LOGIN, json={"email": email, "password": "a" * 73}
        )
        assert response.status_code == 401


async def test_login_takes_the_same_time_for_unknown_emails(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    known, unknown = [
        statistics.median([await _login_seconds(async_client, email) for _ in range(3)])
        for email in (user.email, "nobody@example.com")
    ]
    assert unknown > known / 2


async def test_login_does_not_freeze_the_event_loop(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    login = asyncio.create_task(_login_seconds(async_client, user.email))
    pauses = []
    while not login.done():
        started = time.perf_counter()
        await asyncio.sleep(TICK_SECONDS)
        pauses.append(time.perf_counter() - started)
    await login
    assert max(pauses) < MAX_PAUSE_SECONDS
