"""The settings must refuse to boot with an insecure or broken configuration."""

import pytest
from pydantic import ValidationError

from app.config import MIN_JWT_SECRET_LENGTH, Settings

DATABASE_URL = "postgresql+asyncpg://user:pass@localhost/db"
STRONG_SECRET = "s" * MIN_JWT_SECRET_LENGTH


def _settings(**values: str) -> Settings:
    return Settings(_env_file=None, DATABASE_URL=DATABASE_URL, **values)


def test_jwt_secret_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        _settings()


@pytest.mark.parametrize("secret", ["", "abc", "change-me-in-production"])
def test_short_or_published_jwt_secret_is_rejected(secret: str) -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        _settings(JWT_SECRET_KEY=secret)


@pytest.mark.parametrize("algorithm", ["none", "RS256", "typo"])
def test_only_hmac_algorithms_are_accepted(algorithm: str) -> None:
    with pytest.raises(ValidationError, match="JWT_ALGORITHM"):
        _settings(JWT_SECRET_KEY=STRONG_SECRET, JWT_ALGORITHM=algorithm)


def test_a_configuration_error_never_prints_the_secret() -> None:
    with pytest.raises(ValidationError) as error:
        _settings(JWT_SECRET_KEY="short-but-real")
    assert "short-but-real" not in str(error.value)


def test_unknown_variables_in_env_file_do_not_break_startup(
    tmp_path: pytest.TempPathFactory,
) -> None:
    env_file = f"{tmp_path}/.env"
    with open(env_file, "w") as handle:
        handle.write(f"JWT_SECRET_KEY={STRONG_SECRET}\nUNRELATED_TOOL_VAR=1\n")
    assert Settings(_env_file=env_file, DATABASE_URL=DATABASE_URL)
