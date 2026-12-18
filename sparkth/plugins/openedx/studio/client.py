"""The Open edX client a Studio session's tools use: it acts as the author, with the author's own token.

This module was generated with LLM (Claude) assistance.
"""

from sparkth.lib.i18n import _
from sparkth.plugins.openedx.client import OpenEdxApiClient
from sparkth.plugins.openedx.exceptions import StudioSessionExpired
from sparkth.plugins.openedx.studio.cache import delete_author_token


def get_session_expired_error() -> StudioSessionExpired:
    """Return the error of a Studio session that has no usable author token, worded for the author."""
    return StudioSessionExpired(str(_("Your Studio session has expired. Send your message again.")))


class StudioAuthorClient(OpenEdxApiClient):
    """Open edX client that sends the token Studio minted for the author with every request.

    It holds no stored settings and never grants a token. When Open edX rejects the author's
    token, the session is over: the cached token is dropped and the request is not retried.
    """

    def __init__(self, site_id: str, lms_url: str, studio_url: str, author_token: str, user_id: int) -> None:
        """Build the client of one author of one site.

        Args:
            site_id: The id of the Open edX site the session belongs to.
            lms_url: The site's LMS base URL.
            studio_url: The site's Studio base URL.
            author_token: The token Studio minted for the author.
            user_id: The Sparkth user the client acts for.
        """
        super().__init__(lms_url, user_id)
        self.site_id = site_id
        self.site_studio_url = studio_url.rstrip("/")
        self.access_token = author_token

    @property
    def studio_url(self) -> str:
        """The site's Studio base URL, without a trailing slash."""
        return self.site_studio_url

    async def _replace_rejected_token(self) -> None:
        """End the session whose token Open edX rejected.

        Raises:
            StudioSessionExpired: Always. No other token can be granted for the author.
        """
        await delete_author_token(self.user_id, self.site_id)
        raise get_session_expired_error()
