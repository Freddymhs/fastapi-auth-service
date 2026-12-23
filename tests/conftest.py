import asyncio
import os
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import make_url, text

TEST_DATABASE_SUFFIX = "_test"
COMPOSE_DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5433/app_db"

# Tests truncate tables, so they always run on "<database>_test", never on dev data.
# This has to happen before importing the app, which reads the settings on import.
_configured_url = make_url(os.environ.get("DATABASE_URL", COMPOSE_DATABASE_URL))
_database = str(_configured_url.database).removesuffix(TEST_DATABASE_SUFFIX)
TEST_DATABASE_URL = _configured_url.set(database=f"{_database}{TEST_DATABASE_SUFFIX}")
os.environ["DATABASE_URL"] = TEST_DATABASE_URL.render_as_string(hide_password=False)
os.environ["JWT_SECRET_KEY"] = "test-only-secret-" + "x" * 32

from app.core.database import engine  # noqa: E402
from app.core.exceptions import DomainError, domain_error_handler  # noqa: E402
from app.core.guards import require_roles  # noqa: E402
from app.core.rate_limit import limiter  # noqa: E402
from app.main import app  # noqa: E402
from app.models.base import Base  # noqa: E402

PASSWORD = "Correct-Horse-1"
MIGRATIONS_DIR = Path(__file__).parent.parent / "migrations"


@dataclass(frozen=True)
class RegisteredUser:
    id: str
    email: str
    password: str
    access_token: str
    refresh_token: str


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    return config


async def execute_sql(statement: str) -> None:
    async with engine.begin() as connection:
        await connection.execute(text(statement))


async def _create_test_database() -> None:
    admin_url = TEST_DATABASE_URL.set(drivername="postgresql", database="postgres")
    connection = await asyncpg.connect(admin_url.render_as_string(hide_password=False))
    try:
        exists = await connection.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", TEST_DATABASE_URL.database
        )
        if not exists:
            await connection.execute(f'CREATE DATABASE "{TEST_DATABASE_URL.database}"')
    finally:
        await connection.close()


@pytest.fixture(scope="session", autouse=True)
async def database_schema() -> AsyncGenerator[None, None]:
    await _create_test_database()
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
    await asyncio.to_thread(command.upgrade, alembic_config(), "head")
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def empty_tables(database_schema: None) -> None:
    async with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            await connection.execute(text(f'TRUNCATE "{table.name}" CASCADE'))


@pytest.fixture(autouse=True)
def fresh_rate_limits() -> None:
    limiter.reset()


@pytest.fixture
async def async_client() -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def admin_client() -> AsyncGenerator[AsyncClient, None]:
    """Client for a tiny app whose only route, /admin, requires the admin role."""
    admin_app = FastAPI()
    admin_app.add_exception_handler(DomainError, domain_error_handler)  # type: ignore[arg-type]
    admin_app.get("/admin", dependencies=[require_roles("admin")])(lambda: "ok")
    transport = ASGITransport(app=admin_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def user(async_client: AsyncClient) -> RegisteredUser:
    email = "ana@example.com"
    registered = await async_client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "full_name": "Ana"},
    )
    assert registered.status_code == 201, registered.text
    logged_in = await async_client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert logged_in.status_code == 200, logged_in.text
    tokens = logged_in.json()["data"]
    return RegisteredUser(
        id=registered.json()["data"]["id"],
        email=email,
        password=PASSWORD,
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
    )
