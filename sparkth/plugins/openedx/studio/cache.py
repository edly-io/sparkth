"""What a Studio session keeps in the shared cache: the author's token and the courses it may edit.

This module was generated with LLM (Claude) assistance.
"""

from datetime import datetime

from pydantic import ValidationError

from sparkth.lib.cache import CacheService, get_cache_service
from sparkth.lib.log import get_logger
from sparkth.lib.models import utc_now
from sparkth.lib.settings import get_settings
from sparkth.plugins.openedx.constants import (
    STUDIO_AUTHOR_TOKEN_CACHE_PREFIX,
    STUDIO_AUTHOR_TOKEN_TTL_MARGIN_SECONDS,
    STUDIO_COURSE_ACCESS_CACHE_PREFIX,
    STUDIO_COURSE_ACCESS_TTL_SECONDS,
)
from sparkth.plugins.openedx.studio.access import CourseAccess

logger = get_logger(__name__)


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


async def delete_author_token(user_id: int, site_id: str) -> None:
    """Drop the author token cached for this user and site, which ends their Studio session."""
    cache = _get_cache()
    await cache.delete(cache.make_key(STUDIO_AUTHOR_TOKEN_CACHE_PREFIX, str(user_id), site_id))


async def get_cached_course_access_or_none(user_id: int, site_id: str, course_key: str) -> CourseAccess | None:
    """Return Studio's cached access answer for this user, site and course.

    Returns:
        The answer, or ``None`` when none is cached, it has expired, or it cannot be read.
    """
    cache = _get_cache()
    cached = await cache.get(cache.make_key(STUDIO_COURSE_ACCESS_CACHE_PREFIX, str(user_id), site_id, course_key))
    if cached is None:
        return None
    try:
        return CourseAccess.model_validate_json(cached)
    except ValidationError as e:
        # Log only where each field failed; the error's input holds the author's details.
        problems = [(".".join(map(str, error["loc"])), error["type"]) for error in e.errors()]
        logger.warning(f"Ignored a cached course access answer for Open edX site '{site_id}': {problems}")
        return None


async def store_course_access(access: CourseAccess, user_id: int, site_id: str) -> None:
    """Cache Studio's access answer for this user, site and course for a few minutes."""
    cache = _get_cache()
    key = cache.make_key(STUDIO_COURSE_ACCESS_CACHE_PREFIX, str(user_id), site_id, access.course_key)
    await cache.set(key, access.model_dump_json(), STUDIO_COURSE_ACCESS_TTL_SECONDS)
