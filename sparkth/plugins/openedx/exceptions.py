"""Open edX plugin exceptions."""


class StudioSessionsDisabled(Exception):
    """Raised when a Studio session is asked for while Studio sessions are switched off."""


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
