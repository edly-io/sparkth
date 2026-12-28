import json
from functools import lru_cache
from typing import Any

import redis.asyncio as aioredis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError

from sparkth.core.constants import REDIS_SOCKET_TIMEOUT_SECONDS
from sparkth.lib.log import get_logger

logger = get_logger(__name__)


class CacheService:
    """Async Redis cache of string values, each stored with a TTL; it connects on first use."""

    def __init__(self, redis_url: str, default_ttl: int = 3600):
        self.redis_url = redis_url
        self.default_ttl = default_ttl
        self._redis: aioredis.Redis | None = None

    async def connect(self) -> None:
        """Open the Redis client if it is not open yet.

        The client gives up on a connection or a command after ``REDIS_SOCKET_TIMEOUT_SECONDS``.
        """
        if self._redis is None:
            try:
                self._redis = await aioredis.from_url(
                    self.redis_url,
                    encoding="utf-8",
                    decode_responses=True,
                    socket_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
                    socket_connect_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
                )
                logger.info("Connected to Redis successfully")
            except (RedisConnectionError, RedisTimeoutError) as e:
                logger.error(f"Failed to connect to Redis: {e}")
                raise

    async def disconnect(self) -> None:
        if self._redis:
            await self._redis.aclose()
            self._redis = None
            logger.info("Disconnected from Redis")

    async def get(self, key: str) -> str | None:
        """Return the value stored at ``key``, or ``None`` when it is missing.

        A Redis error is logged and swallowed, and ``None`` is returned.
        """
        await self.connect()

        if self._redis is None:
            raise RuntimeError("Failed to establish Redis connection")

        try:
            value: bytes | str | None = await self._redis.get(key)
            # The client is created with decode_responses=True, so values come back as str.
            if isinstance(value, bytes):
                return value.decode("utf-8")
            return value
        except RedisError as e:
            logger.warning(f"Cache get failed for key '{key}': {e}")
            return None

    async def set(self, key: str, value: str, ttl: int | None = None, *, only_if_missing: bool = False) -> bool:
        """Store ``value`` at ``key`` for ``ttl`` seconds and return ``True``.

        - A ``ttl`` of ``None`` or ``0`` falls back to the default TTL.
        - With ``only_if_missing``, a key that already holds a value keeps it, and ``False`` is returned.
        - A Redis error is logged and swallowed, and ``False`` is returned.
        """
        if not self._redis:
            await self.connect()

        ttl = ttl or self.default_ttl

        try:
            stored = await self._redis.set(key, value, ex=ttl, nx=only_if_missing)  # type: ignore
            return bool(stored)
        except RedisError as e:
            logger.warning(f"Cache set failed for key '{key}': {e}")
            return False

    async def delete(self, key: str) -> bool:
        """Remove ``key`` and return ``True`` if a value was removed, ``False`` if none was stored.

        A Redis error is logged and swallowed, and ``False`` is returned.
        """
        if not self._redis:
            await self.connect()

        try:
            result = await self._redis.delete(key)  # type: ignore
            res: bool = result > 0
            return res
        except RedisError as e:
            logger.warning(f"Cache delete failed for key '{key}': {e}")
            return False

    async def exists(self, key: str) -> bool:
        if not self._redis:
            await self.connect()

        try:
            result = await self._redis.exists(key)  # type: ignore
            res: bool = result > 0
            return res
        except RedisError as e:
            logger.warning(f"Cache exists check failed for key '{key}': {e}")
            return False

    async def get_json(self, key: str) -> Any | None:
        value = await self.get(key)
        if value:
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                logger.warning(f"Failed to parse JSON for key '{key}'")
                return None
        return None

    async def set_json(self, key: str, value: Any, ttl: int | None = None) -> bool:
        try:
            json_str = json.dumps(value)
            return await self.set(key, json_str, ttl)
        except (TypeError, ValueError) as e:
            logger.warning(f"Failed to serialize JSON for key '{key}': {e}")
            return False

    def make_key(self, *parts: str) -> str:
        """Join ``parts`` with ``:`` into one key: ``make_key("openedx", "7")`` is ``"openedx:7"``."""
        return ":".join(str(part) for part in parts)


@lru_cache(maxsize=1)
def get_cache_service(redis_url: str, default_ttl: int = 3600) -> CacheService:
    """Return the shared ``CacheService``; calls with the same arguments get the same instance."""
    return CacheService(redis_url, default_ttl)
