"""Tests for the Redis cache service."""

import asyncio
from collections.abc import AsyncGenerator

import pytest

from sparkth.core.cache import CacheService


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


async def test_get_gives_the_missing_key_answer_when_redis_stops_answering(silent_redis_cache: CacheService) -> None:
    value = await asyncio.wait_for(silent_redis_cache.get("foo"), 5)

    assert value is None


async def test_set_gives_the_failed_answer_when_redis_stops_answering(silent_redis_cache: CacheService) -> None:
    stored = await asyncio.wait_for(silent_redis_cache.set("foo", "bar"), 5)

    assert stored is False
