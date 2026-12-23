"""Every error, expected or not, follows the documented contract."""

import logging
from collections.abc import Generator
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from app.core.database import async_session_factory
from app.core.exceptions import http_exception_handler
from app.main import app
from app.models.user import User

CONTRACT_KEYS = {"statusCode", "error", "message", "meta"}
INTERNAL_DETAIL = "internal-detail-canary"
BROKEN_ROUTE = "/broken-route-for-tests"


@pytest.fixture
def broken_route() -> Generator[str, None, None]:
    async def explode() -> None:
        raise RuntimeError(INTERNAL_DETAIL)

    original_routes = list(app.router.routes)
    app.add_api_route(BROKEN_ROUTE, explode)
    yield BROKEN_ROUTE
    app.router.routes[:] = original_routes


async def test_404_follows_the_contract(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/v1/nonexistent")
    assert response.status_code == 404
    assert set(response.json()) == CONTRACT_KEYS
    assert response.json()["error"] == "NOT_FOUND"


async def test_405_follows_the_contract_and_keeps_allow(
    async_client: AsyncClient,
) -> None:
    response = await async_client.get("/api/v1/auth/login")
    assert response.status_code == 405
    assert response.json()["error"] == "METHOD_NOT_ALLOWED"
    assert response.headers["allow"] == "POST"


async def test_unhandled_error_is_a_clean_500(
    async_client: AsyncClient, broken_route: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR):
        response = await async_client.get(
            broken_route, headers={"Origin": "http://localhost:3000"}
        )
    assert response.status_code == 500
    assert set(response.json()) == CONTRACT_KEYS
    assert INTERNAL_DETAIL not in response.text
    assert INTERNAL_DETAIL in caplog.text
    for header in (
        "x-request-id",
        "x-content-type-options",
        "access-control-allow-origin",
    ):
        assert header in response.headers


@pytest.mark.parametrize(
    ("status", "detail", "expected"),
    [
        (499, "client closed", {"error": "HTTP_ERROR", "message": "client closed"}),
        (
            409,
            {"code": "DUP"},
            {"error": "CONFLICT", "message": "Conflict", "details": {"code": "DUP"}},
        ),
    ],
)
async def test_http_exception_keeps_its_status_and_detail(
    status: int, detail: Any, expected: dict[str, Any]
) -> None:
    app = FastAPI()
    app.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore[arg-type]

    @app.get("/")
    async def fail() -> None:
        raise HTTPException(status_code=status, detail=detail)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/")
    assert response.status_code == status
    body = response.json()
    assert {key: body.get(key) for key in expected} == expected


async def test_401_says_how_to_authenticate(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/v1/auth/me")
    assert response.headers["www-authenticate"] == "Bearer"


async def test_database_errors_do_not_carry_the_password_hash() -> None:
    def new_user() -> User:
        return User(email="twice@example.com", hashed_password="hash-canary")

    with pytest.raises(IntegrityError) as error:
        async with async_session_factory() as session, session.begin():
            session.add_all([new_user(), new_user()])
    assert "hash-canary" not in str(error.value)
