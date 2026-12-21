"""Tests for the Redis cache service."""

import asyncio

from sparkth.core.cache import CacheService


async def hold_the_connection_open(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    await asyncio.sleep(3600)


async def test_get_gives_the_missing_key_answer_when_redis_stops_answering() -> None:
    server = await asyncio.start_server(hold_the_connection_open, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    cache = CacheService(f"redis://127.0.0.1:{port}")
    try:
        value = await asyncio.wait_for(cache.get("foo"), timeout=5)
    finally:
        await cache.disconnect()
        server.close()

    assert value is None


async def test_set_gives_the_failed_answer_when_redis_stops_answering() -> None:
    server = await asyncio.start_server(hold_the_connection_open, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    cache = CacheService(f"redis://127.0.0.1:{port}")
    try:
        stored = await asyncio.wait_for(cache.set("foo", "bar"), timeout=5)
    finally:
        await cache.disconnect()
        server.close()

    assert stored is False
