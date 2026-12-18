"""Open edX plugin exceptions."""

from sparkth.lib.exceptions import AuthenticationError
from sparkth.lib.mcp.exceptions import ToolFailure


class StudioSessionsDisabled(Exception):
    """Raised when a Studio session is asked for, or a turn is sent in one, while Studio sessions are switched off."""


class OpenEdxSiteNotFound(Exception):
    """Raised when no enabled Open edX site has the given id.

    One exception for an unknown site and a disabled one: telling a caller a site exists but is
    off would confirm it to someone who should not know.
    """


class InvalidOpenEdxSite(Exception):
    """Raised when the details given to register an Open edX site cannot be used."""


class InvalidAuthorToken(Exception):
    """Raised when an author token is not one the named site signed for use now."""


class AuthorEmailNotVerified(Exception):
    """Raised when the site has not verified the email of the author asking for a session."""


class AuthorEmailAlreadyRegistered(Exception):
    """Raised when a new author's email already belongs to a Sparkth account."""


class AuthorEmailTooLong(Exception):
    """Raised when a new author's email is longer than a Sparkth account can hold."""


class CourseAccessDenied(Exception):
    """Raised when Studio says the author may not edit the course, or does not know the course."""


class ComposeDisabledForCourse(Exception):
    """Raised when the author may edit the course but Compose is switched off for it."""


class CourseAccessCheckFailed(Exception):
    """Raised when Studio could not be asked whether the author may edit the course."""


class StudioSessionStoreUnavailable(Exception):
    """Raised when a Studio session cannot be kept because the cache did not store the author's token."""


class StudioSessionExpired(AuthenticationError, ToolFailure):
    """Raised when a Studio session has no author token to act with, or Open edX no longer accepts it.

    The message is the sentence the author is shown. It is an authentication error, so a tool that
    meets it during a call reports it like any other, and a tool failure, so an agent reads the
    sentence when it is raised before the call starts.
    """

    def __init__(self, message: str) -> None:
        super().__init__(401, message)

    def _format_message(self) -> str:
        """Return the sentence alone, without the status the base class appends."""
        return self.message


class StudioToolRefused(ToolFailure):
    """Raised when a tool is asked for something a Studio session may not do.

    The message is written for the agent that called the tool, to pass on to the author.
    """


class StudioSessionRequired(Exception):
    """Raised when a request that only a Studio session may make comes from any other login."""
