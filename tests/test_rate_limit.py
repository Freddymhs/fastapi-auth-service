"""Rate limits have to be enforced, not only configured."""

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from slowapi.errors import RateLimitExceeded

from app.config import settings
from app.core.exceptions import rate_limit_exceeded_handler
from app.core.rate_limit import limit_auth_attempts, limiter

LOGIN = "/api/v1/auth/login"
REGISTER = "/api/v1/auth/register"
WRONG_CREDENTIALS = {"email": "nobody@example.com", "password": "wrong-password"}


async def _spend_login_attempts(client: AsyncClient) -> None:
    for _ in range(settings.AUTH_RATE_LIMIT_TIMES):
        response = await client.post(LOGIN, json=WRONG_CREDENTIALS)
        assert response.status_code == 401


async def test_login_is_blocked_after_too_many_attempts(
    async_client: AsyncClient,
) -> None:
    await _spend_login_attempts(async_client)
    blocked = await async_client.post(LOGIN, json=WRONG_CREDENTIALS)
    assert blocked.status_code == 429
    assert blocked.json()["error"] == "RATE_LIMITED"
    assert int(blocked.headers["retry-after"]) == settings.RATE_LIMIT_SECONDS
    assert "x-request-id" in blocked.headers


async def test_register_is_blocked_after_too_many_attempts(
    async_client: AsyncClient,
) -> None:
    invalid_account = {"email": "nobody@example.com", "password": "x" * 9}
    statuses = [
        (await async_client.post(REGISTER, json=invalid_account)).status_code
        for _ in range(settings.AUTH_RATE_LIMIT_TIMES + 1)
    ]
    assert statuses[-1] == 429
    assert 429 not in statuses[:-1]


async def test_blocking_login_does_not_block_other_routes(
    async_client: AsyncClient,
) -> None:
    await _spend_login_attempts(async_client)
    assert (await async_client.get("/health")).status_code == 200


@pytest.mark.parametrize("path", ["/health", "/api/v1/auth/me"])
async def test_general_limit_applies_to_every_route(
    async_client: AsyncClient, path: str
) -> None:
    for _ in range(settings.RATE_LIMIT_TIMES):
        assert (await async_client.get(path)).status_code != 429
    blocked = await async_client.get(path)
    assert blocked.status_code == 429
    assert blocked.json()["error"] == "RATE_LIMITED"


async def test_strict_limit_counts_every_value_of_a_path_parameter() -> None:
    app = FastAPI()
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)  # type: ignore[arg-type]
    app.state.limiter = limiter

    @app.get("/verify/{code}")
    @limit_auth_attempts
    async def verify(request: Request, code: str) -> str:
        return code

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        statuses = [
            (await client.get(f"/verify/{code}")).status_code
            for code in range(settings.AUTH_RATE_LIMIT_TIMES + 1)
        ]
    assert statuses[-1] == 429
