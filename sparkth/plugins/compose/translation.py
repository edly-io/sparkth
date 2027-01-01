"""Translating a message whose placeholders are filled in, with the English message as the fallback."""

from collections.abc import Mapping

from sparkth.lib.i18n import get_locale, gettext
from sparkth.lib.log import get_logger

logger = get_logger(__name__)


def get_filled_translation(msgid: str, values: Mapping[str, object]) -> str:
    """Get the translation of a message with its placeholders filled in.

    A translation that cannot be filled in is logged with its locale and the error, but without the values, and
    replaced by the English message, whose placeholders were checked when it was declared.

    Args:
        msgid: The English message, with its placeholders in braces.
        values: The value of each placeholder.

    Returns:
        The translated text, or the English text when the translation cannot be filled in.
    """
    try:
        return gettext(msgid).format(**values)
    except (KeyError, IndexError, ValueError) as error:
        logger.warning(
            "The %s translation of %r cannot be filled in (%s: %s), so the English text is shown",
            get_locale(),
            msgid,
            type(error).__name__,
            error,
        )
        return msgid.format(**values)
