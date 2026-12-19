"""What a Studio session keeps in the shared cache: the author's token and the courses it may edit.

This module was generated with LLM (Claude) assistance.
"""

from datetime import datetime

from sparkth.lib.cache import CacheService, get_cache_service
from sparkth.lib.models import utc_now
from sparkth.lib.settings import get_settings
from sparkth.plugins.openedx.constants import (
    STUDIO_AUTHOR_TOKEN_CACHE_PREFIX,
    STUDIO_AUTHOR_TOKEN_TTL_MARGIN_SECONDS,
    STUDIO_COURSE_ACCESS_CACHE_PREFIX,
    STUDIO_COURSE_ACCESS_TTL_SECONDS,
)
from sparkth.plugins.openedx.studio.access import CourseAccess


def _get_cache() -> CacheService:
    """Return the shared cache."""
    settings = get_settings()
    return get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)


def get_author_token_ttl(expires_at: datetime) -> int:
    """Return the seconds an author token may still be used for, a margin short of its own expiry.

    Zero or less means the token is too close to expiring to open a session with.
    """
    return int((expires_at - utc_now()).total_seconds()) - STUDIO_AUTHOR_TOKEN_TTL_MARGIN_SECONDS


async def get_author_token_or_none(user_id: int, site_id: str) -> str | None:
    """Return the author token cached for this user and site, or ``None`` when none is live."""
    cache = _get_cache()
    return await cache.get(cache.make_key(STUDIO_AUTHOR_TOKEN_CACHE_PREFIX, str(user_id), site_id))


async def store_author_token(token: str, user_id: int, site_id: str, ttl: int) -> bool:
    """Cache the author token for this user and site for ``ttl`` seconds, and return whether it was stored.

    The token is stored in Redis as plain text. That is acceptable because it is short-lived and
    the entry expires before it does.
    """
    cache = _get_cache()
    return await cache.set(cache.make_key(STUDIO_AUTHOR_TOKEN_CACHE_PREFIX, str(user_id), site_id), token, ttl)


async def store_course_access(access: CourseAccess, user_id: int, site_id: str) -> None:
    """Cache Studio's access answer for this user, site and course for a few minutes."""
    cache = _get_cache()
    key = cache.make_key(STUDIO_COURSE_ACCESS_CACHE_PREFIX, str(user_id), site_id, access.course_key)
    await cache.set(key, access.model_dump_json(), STUDIO_COURSE_ACCESS_TTL_SECONDS)
