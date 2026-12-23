"""A fresh database must be usable after `alembic upgrade head` and nothing else."""

import asyncio

import pytest
from alembic import command
from sqlalchemy import text

from app.config import settings
from app.core.database import engine
from seed import SEED_USERS, seed
from tests.conftest import alembic_config


async def test_migrations_match_the_models() -> None:
    # Raises if autogenerate would still find something to add or remove.
    await asyncio.to_thread(command.check, alembic_config())


async def _count_users() -> int:
    async with engine.connect() as connection:
        return int(await connection.scalar(text("SELECT count(*) FROM users")) or 0)


async def test_seed_runs_on_a_migrated_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DEBUG", True)
    await seed()
    assert await _count_users() == len(SEED_USERS)


async def test_seed_refuses_to_create_known_passwords_outside_debug(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DEBUG", False)
    with pytest.raises(RuntimeError, match="DEBUG"):
        await seed()
    assert await _count_users() == 0


async def test_migrations_accept_a_url_with_escaped_characters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    escaped = settings.DATABASE_URL.replace("://p", "://%70")
    assert "%" in escaped
    monkeypatch.setattr(settings, "DATABASE_URL", escaped)
    await asyncio.to_thread(command.current, alembic_config())
