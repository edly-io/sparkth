"""Tests for the checks the settings run on their values at startup.

Authored with LLM (Claude) assistance."""

import traceback

import pytest
from pydantic import ValidationError

from sparkth.core.config import Settings


@pytest.mark.parametrize(
    "redis_url",
    ["redis://localhost:6379/0", "rediss://cache.example.com:6380/1", "unix:///var/run/redis.sock"],
    ids=["plain", "tls", "unix_socket"],
)
def test_a_well_formed_redis_url_is_accepted(redis_url: str) -> None:
    settings = Settings(
        _env_file=None,
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        ANALYTICS_DATABASE_URL="sqlite+aiosqlite:///:memory:",
        SECRET_KEY="test-secret",
        ENCRYPTION_KEY="test-key",
        REDIS_URL=redis_url,
    )

    assert settings.REDIS_URL == redis_url


@pytest.mark.parametrize(
    "redis_url",
    [
        "localhost:6379",
        "http://localhost:6379",
        "",
        "redis://localhost:notaport/0",
        "redis://localhost:6379/0?socket_timeout=soon",
        "redis://localhost:6379/0?max_connections=-1",
    ],
    ids=["no_scheme", "wrong_scheme", "empty", "port_not_a_number", "option_of_the_wrong_type", "option_out_of_range"],
)
def test_a_malformed_redis_url_is_rejected_at_startup(redis_url: str) -> None:
    with pytest.raises(ValidationError, match="REDIS_URL"):
        Settings(
            _env_file=None,
            DATABASE_URL="sqlite+aiosqlite:///:memory:",
            ANALYTICS_DATABASE_URL="sqlite+aiosqlite:///:memory:",
            SECRET_KEY="test-secret",
            ENCRYPTION_KEY="test-key",
            REDIS_URL=redis_url,
        )


@pytest.mark.parametrize(
    "redis_url",
    [
        "http://:hunter@localhost:6379/0",
        "redis://:hunter@localhost:notaport/0",
        "redis://:hunter/2@localhost:6379/0",
        "redis://:hunter#2@localhost:6379/0",
    ],
    ids=["wrong_scheme", "port_not_a_number", "slash_in_password", "hash_in_password"],
)
def test_a_rejected_redis_url_does_not_print_its_password(redis_url: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            _env_file=None,
            DATABASE_URL="sqlite+aiosqlite:///:memory:",
            ANALYTICS_DATABASE_URL="sqlite+aiosqlite:///:memory:",
            SECRET_KEY="test-secret",
            ENCRYPTION_KEY="test-key",
            REDIS_URL=redis_url,
        )

    assert "hunter" not in "".join(traceback.format_exception(exc_info.value))
