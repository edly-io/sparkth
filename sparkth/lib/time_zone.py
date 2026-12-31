"""The time zone of the user making the running request.

A browser tells its time zone with each chat request. Code that runs for the request, such as a tool, reads it here
to give a date written without a zone the user's own zone. A name the server does not know counts as no time zone.
"""

# This file was generated with LLM assistance.

from contextvars import ContextVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sparkth.lib.log import get_logger

logger = get_logger(__name__)

# The time zone of the user making the request, bound per request.
_user_time_zone: ContextVar[ZoneInfo | None] = ContextVar("user_time_zone", default=None)


def get_time_zone_or_none(name: str | None) -> ZoneInfo | None:
    """Get the time zone an IANA name stands for.

    Args:
        name: The IANA name, such as `Asia/Karachi`, or None.

    Returns:
        The time zone, or None when no name is given or the server does not know the name.
    """
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError, OSError:
        logger.warning("Unknown time zone name %.64r is treated as no time zone", name)
        return None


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
