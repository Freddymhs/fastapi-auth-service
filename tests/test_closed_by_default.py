"""Forgetting the guard on a new endpoint must not publish it."""

from collections.abc import AsyncGenerator

import pytest
from fastapi import APIRouter, FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.v1.router import v1_router
from app.core.decorators import public
from app.core.exceptions import DomainError, domain_error_handler
from tests.conftest import RegisteredUser, bearer


async def _endpoint() -> str:
    return "ok"


@public
async def _public_endpoint() -> str:
    return "ok"


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    new_feature = APIRouter()
    new_feature.get("/forgotten")(_endpoint)
    new_feature.get("/open")(_public_endpoint)
    original_routes = list(v1_router.routes)
    v1_router.include_router(new_feature)
    app = FastAPI()
    app.add_exception_handler(DomainError, domain_error_handler)  # type: ignore[arg-type]
    app.include_router(v1_router)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    v1_router.routes[:] = original_routes


async def test_route_without_guard_needs_a_token(
    client: AsyncClient, user: RegisteredUser
) -> None:
    anonymous = await client.get("/api/v1/forgotten")
    signed_in = await client.get("/api/v1/forgotten", headers=bearer(user.access_token))
    assert anonymous.status_code == 401
    assert signed_in.status_code == 200


async def test_public_decorator_opens_a_route(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/open")).status_code == 200
