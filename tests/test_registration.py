"""Registration input that used to create duplicates or crash with a 500."""

import asyncio

import pytest
from httpx import AsyncClient

from tests.conftest import PASSWORD, RegisteredUser, execute_sql

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"


async def _register(client: AsyncClient, email: str, full_name: str = "") -> int:
    response = await client.post(
        REGISTER, json={"email": email, "password": PASSWORD, "full_name": full_name}
    )
    return response.status_code


async def test_same_email_in_another_case_is_a_duplicate(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    assert await _register(async_client, user.email.upper()) == 400


async def test_login_ignores_the_case_of_the_email(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    response = await async_client.post(
        LOGIN, json={"email": user.email.title(), "password": user.password}
    )
    assert response.status_code == 200


async def test_simultaneous_registrations_only_one_wins(
    async_client: AsyncClient,
) -> None:
    statuses = await asyncio.gather(
        *[_register(async_client, "race@example.com") for _ in range(5)]
    )
    assert sorted(statuses) == [201, 400, 400, 400, 400]


@pytest.mark.parametrize("full_name", ["n" * 256, "nul\x00byte"])
async def test_full_name_the_database_cannot_store_is_a_422(
    async_client: AsyncClient, full_name: str
) -> None:
    assert await _register(async_client, "name@example.com", full_name) == 422


async def test_another_constraint_is_not_reported_as_a_taken_email(
    async_client: AsyncClient,
) -> None:
    await execute_sql("ALTER TABLE users ADD CONSTRAINT tmp CHECK (full_name <> 'no')")
    try:
        status = await _register(async_client, "free@example.com", "no")
    finally:
        await execute_sql("ALTER TABLE users DROP CONSTRAINT tmp")
    assert status == 500
