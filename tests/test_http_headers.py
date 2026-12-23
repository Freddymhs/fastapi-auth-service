"""CORS, cookies, request id and the CSP of the documentation pages."""

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.middleware.response_wrapper import ResponseWrapperMiddleware

EVIL_ORIGIN = "https://evil.example"


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_wildcard_cors_never_allows_credentials() -> None:
    settings = Settings(_env_file=None, CORS_ORIGINS="*")
    app = FastAPI()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=settings.cors_allow_credentials,
    )
    async with _client(app) as client:
        response = await client.get(
            "/", headers={"Origin": EVIL_ORIGIN, "Cookie": "a=1"}
        )
    assert response.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in response.headers


async def test_unlisted_origin_gets_no_cors_headers(async_client: AsyncClient) -> None:
    response = await async_client.get("/health", headers={"Origin": EVIL_ORIGIN})
    assert "access-control-allow-origin" not in response.headers


async def test_wrapped_response_keeps_every_cookie() -> None:
    app = FastAPI()
    app.add_middleware(ResponseWrapperMiddleware)

    @app.get("/cookies")
    async def set_two_cookies(response: Response) -> dict[str, bool]:
        response.set_cookie("access", "1")
        response.set_cookie("refresh", "2")
        return {"ok": True}

    async with _client(app) as client:
        response = await client.get("/cookies")
    assert response.json()["data"] == {"ok": True}
    assert len(response.headers.get_list("set-cookie")) == 2


async def test_request_id_from_the_client_is_kept_when_sane(
    async_client: AsyncClient,
) -> None:
    response = await async_client.get("/health", headers={"X-Request-ID": "abc-123"})
    assert response.headers["x-request-id"] == "abc-123"


async def test_request_id_from_the_client_is_replaced_when_abusive(
    async_client: AsyncClient,
) -> None:
    for request_id in ("A" * 5000, "<script>", ""):
        response = await async_client.get(
            "/health", headers={"X-Request-ID": request_id}
        )
        assert response.headers["x-request-id"] != request_id
        assert len(response.headers["x-request-id"]) == 12


async def test_docs_csp_allows_the_assets_the_page_loads(
    async_client: AsyncClient,
) -> None:
    docs = await async_client.get("/docs")
    api = await async_client.get("/health")
    assert "https://cdn.jsdelivr.net" in docs.text
    assert "https://cdn.jsdelivr.net" in docs.headers["content-security-policy"]
    assert api.headers["content-security-policy"] == "default-src 'self'"
