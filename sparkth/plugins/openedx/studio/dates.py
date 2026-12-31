"""The date text Studio and its blocks take."""

# This file was generated with LLM assistance.

from datetime import UTC

from sparkth.plugins.storyboard.lib.schemas import SourcedDate

# The format Studio writes a date in, always in UTC.
_DATE_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def get_date_text(date: SourcedDate) -> str:
    """Get a date as the text Studio takes: the same moment in UTC, to the second.

    Args:
        date: The date, which carries its time zone.

    Returns:
        The moment in UTC, such as ``2027-01-10T09:00:00Z``.
    """
    return date.value.astimezone(UTC).strftime(_DATE_FORMAT)
