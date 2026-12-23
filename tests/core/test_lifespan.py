"""Tests for the startup steps of the app lifespan."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from redis.exceptions import ConnectionError as RedisConnectionError

from sparkth import main
from sparkth.lib.testing import FakeRedis

TOKEN_KEY = "permissions:permission_cache_token"


@asynccontextmanager
async def _open_nothing(*_args: object) -> AsyncIterator[None]:
    yield


@pytest.fixture
def stubbed_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub the startup steps that change process-wide state, so the lifespan can be entered in a test."""
    monkeypatch.setattr(main, "mcp_app", SimpleNamespace(lifespan=_open_nothing))
    monkeypatch.setattr(main, "plugin_lifespan", _open_nothing)
    monkeypatch.setattr(main, "register_plugin_tools", lambda: None)
    monkeypatch.setattr(main, "mount_frontend", lambda application: None)


@pytest.mark.usefixtures("stubbed_startup")
async def test_entering_the_lifespan_replaces_the_permission_cache_token(fake_redis: FakeRedis) -> None:
    fake_redis.store[TOKEN_KEY] = "0" * 32

    async with main.lifespan(FastAPI()):
        token_while_serving = fake_redis.store[TOKEN_KEY]

    assert token_while_serving != "0" * 32


@pytest.mark.usefixtures("stubbed_startup")
async def test_the_lifespan_starts_when_redis_refuses_the_token(
    fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fake_redis, "set", AsyncMock(side_effect=RedisConnectionError("Connection refused")))
    started: list[bool] = []

    async with main.lifespan(FastAPI()):
        started.append(True)

    assert started == [True]
