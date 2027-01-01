"""The time zone of the user making the running request.

A browser tells its time zone with each chat request, and the request's context holds it. A name that is not the
canonical IANA name of a zone the server knows counts as no time zone.
"""

# This file was generated with LLM assistance.

from contextvars import ContextVar
from functools import cache
from zoneinfo import ZoneInfo, available_timezones

from sparkth.lib.log import get_logger

logger = get_logger(__name__)

# The placeholder zone of the tz database, which stands for no place.
_PLACEHOLDER_TIME_ZONE_NAMES = frozenset({"Factory"})

# The longest time zone name a request may carry.
MAX_TIME_ZONE_NAME_LENGTH = 64

# The time zone of the user making the request, bound per request.
_user_time_zone: ContextVar[ZoneInfo | None] = ContextVar("user_time_zone", default=None)


@cache
def _get_known_time_zone_names() -> frozenset[str]:
    """Get the canonical IANA names of the time zones the server knows.

    Returns:
        The names, matched case-exactly, without directories, the `posix/` and `right/` copies or the placeholder zone.
    """
    return frozenset(available_timezones()) - _PLACEHOLDER_TIME_ZONE_NAMES


def get_time_zone_or_none(name: str | None) -> ZoneInfo | None:
    """Get the time zone an IANA name stands for.

    Args:
        name: The IANA name, such as `Asia/Karachi`, or None.

    Returns:
        The time zone, or None when no name is given or the name is not that of a zone the server knows.
    """
    if not name:
        return None
    if name not in _get_known_time_zone_names():
        logger.warning("Unknown time zone name %.64r is treated as no time zone", name)
        return None
    return ZoneInfo(name)


def bind_user_time_zone(name: str | None) -> None:
    """Bind the user's time zone for the rest of this context.

    Set inside the request's own context. Tasks the request spawns copy it, and the next request starts without one.

    Args:
        name: The IANA name of the user's time zone, or None. A name the server does not know binds no time zone.
    """
    _user_time_zone.set(get_time_zone_or_none(name))


def get_user_time_zone_or_none() -> ZoneInfo | None:
    """Get the time zone of the user making the running request.

    Returns:
        The time zone, or None when the request named none or an unknown one.
    """
    return _user_time_zone.get()
