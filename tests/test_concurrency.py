"""Behaviour that only breaks with simultaneous requests or a slow commit."""

import asyncio
from collections.abc import Generator

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from starlette.types import Message, Receive, Scope, Send

from app.core.database import async_session_factory, engine
from app.core.guards import get_current_user
from app.main import app
from app.schemas.auth import RefreshRequest
from app.services.auth import AuthService
from tests.conftest import RegisteredUser, bearer

REGISTER = "/api/v1/auth/register"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"
MORE_THAN_THE_POOL = 40
BLOCKED_SECONDS = 0.3


async def test_simultaneous_requests_do_not_exhaust_the_pool(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    requests = [
        async_client.get(ME, headers=bearer(user.access_token))
        for _ in range(MORE_THAN_THE_POOL)
    ]
    responses = await asyncio.wait_for(asyncio.gather(*requests), timeout=10)
    assert {response.status_code for response in responses} == {200}


async def test_the_guard_returns_its_connection_before_the_endpoint_runs(
    user: RegisteredUser,
) -> None:
    guarded_app = FastAPI()

    @guarded_app.get("/busy", dependencies=[Depends(get_current_user)])
    async def busy_connections() -> int:
        return engine.pool.checkedout()  # type: ignore[attr-defined, no-any-return]

    transport = ASGITransport(app=guarded_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/busy", headers=bearer(user.access_token))
    assert response.json() == 0


@pytest.fixture
def commits_and_responses() -> Generator[list[str], None, None]:
    events: list[str] = []

    def on_commit(_connection: object) -> None:
        events.append("commit")

    event.listen(engine.sync_engine, "commit", on_commit)
    yield events
    event.remove(engine.sync_engine, "commit", on_commit)


async def test_data_is_committed_before_the_client_gets_the_response(
    commits_and_responses: list[str],
) -> None:
    async def recording_app(scope: Scope, receive: Receive, send: Send) -> None:
        async def recording_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                commits_and_responses.append("response")
            await send(message)

        await app(scope, receive, recording_send)

    transport = ASGITransport(app=recording_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            REGISTER, json={"email": "new@example.com", "password": "Correct-Horse-1"}
        )
    assert commits_and_responses == ["commit", "response"]


async def _new_token_while(
    client: AsyncClient, path: str, sent_token: str, refreshed_token: str
) -> tuple[int, str]:
    """POST `sent_token` to `path` while a refresh is about to commit."""
    async with async_session_factory() as session, session.begin():
        refreshed = await AuthService(session).refresh(
            RefreshRequest(refresh_token=refreshed_token)
        )
        other_request = asyncio.create_task(
            client.post(path, json={"refresh_token": sent_token})
        )
        await asyncio.sleep(BLOCKED_SECONDS)
    return (await other_request).status_code, refreshed.refresh_token


async def test_logout_revokes_the_token_a_simultaneous_refresh_is_issuing(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    status, new_token = await _new_token_while(
        async_client, LOGOUT, user.refresh_token, user.refresh_token
    )
    survivor = await async_client.post(REFRESH, json={"refresh_token": new_token})
    assert (status, survivor.status_code) == (204, 401)


async def test_reuse_is_punished_even_while_the_thief_is_refreshing(
    async_client: AsyncClient, user: RegisteredUser
) -> None:
    stolen = await async_client.post(
        REFRESH, json={"refresh_token": user.refresh_token}
    )
    status, new_token = await _new_token_while(
        async_client,
        REFRESH,
        user.refresh_token,
        stolen.json()["data"]["refresh_token"],
    )
    survivor = await async_client.post(REFRESH, json={"refresh_token": new_token})
    assert (status, survivor.status_code) == (401, 401)
