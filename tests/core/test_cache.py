"""Tests for the Redis cache service."""

import asyncio
from collections.abc import AsyncGenerator

import pytest

from sparkth.core.cache import CacheService, get_cache_service
from sparkth.core.config import get_settings
from sparkth.lib.testing import FakeRedis


async def _hold_the_connection_open(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    # Never answers. The read ends when the client hangs up, so the server can close.
    await reader.read()
    writer.close()


@pytest.fixture
async def silent_redis_cache() -> AsyncGenerator[CacheService, None]:
    """Yield a cache service whose Redis server accepts the connection and never answers."""
    async with await asyncio.start_server(_hold_the_connection_open, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        cache = CacheService(f"redis://127.0.0.1:{port}")
        try:
            yield cache
        finally:
            await cache.disconnect()


@pytest.fixture
def fake_redis_cache(fake_redis: FakeRedis) -> CacheService:
    """Return the shared cache service, which stores its values in an in-memory Redis."""
    settings = get_settings()
    return get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)


async def test_get_gives_the_missing_key_answer_when_redis_stops_answering(silent_redis_cache: CacheService) -> None:
    value = await asyncio.wait_for(silent_redis_cache.get("foo"), 5)

    assert value is None


async def test_set_gives_the_failed_answer_when_redis_stops_answering(silent_redis_cache: CacheService) -> None:
    stored = await asyncio.wait_for(silent_redis_cache.set("foo", "bar"), 5)

    assert stored is False


async def test_set_only_if_missing_stores_a_value_at_a_missing_key(fake_redis_cache: CacheService) -> None:
    stored = await fake_redis_cache.set("foo", "bar", only_if_missing=True)

    assert stored is True
    assert await fake_redis_cache.get("foo") == "bar"


async def test_set_only_if_missing_keeps_the_value_a_key_already_holds(fake_redis_cache: CacheService) -> None:
    await fake_redis_cache.set("foo", "bar")

    stored = await fake_redis_cache.set("foo", "baz", only_if_missing=True)

    assert stored is False
    assert await fake_redis_cache.get("foo") == "bar"


async def test_set_replaces_the_value_a_key_already_holds(fake_redis_cache: CacheService) -> None:
    await fake_redis_cache.set("foo", "bar")

    stored = await fake_redis_cache.set("foo", "baz")

    assert stored is True
    assert await fake_redis_cache.get("foo") == "baz"
