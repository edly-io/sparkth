"""Compose plugin exceptions."""


class ConversationNotFound(Exception):
    """Raised when no conversation has the given UUID."""


class UploadedFilesTooLarge(Exception):
    """Raised when a turn's files would take a conversation's uploaded files over the size it may keep."""


class ConversationBusy(Exception):
    """Raised when a turn is sent to a conversation that is still running another turn."""


class DocumentNotFound(Exception):
    """Raised when a document does not exist, is deleted, or belongs to another user.

    One exception for all three: telling a caller a document exists but is not theirs would
    confirm it to someone who cannot see it.
    """


class UnusableAIKey(Exception):
    """Raised when the AI key a turn names cannot run it.

    Each cause is a subclass, so each one maps to its own status.
    """


class AIKeyNotFound(UnusableAIKey):
    """Raised when the caller has no AI key with the id a turn names."""


class AIKeyHasNoModel(UnusableAIKey):
    """Raised when the AI key a turn names has no model set."""


class AIKeyDeactivated(UnusableAIKey):
    """Raised when the AI key a turn names is deactivated."""


class SiteAIKeyUnavailable(UnusableAIKey):
    """Raised when a turn sent from Open edX Studio names no AI key and its site has none that works."""


class SiteModelOverrideRefused(Exception):
    """Raised when a turn that runs on its site's AI key names the model to run on.

    The site pays for the key, so its operator chooses the model.
    """


class StudioContextRefused(Exception):
    """Raised when a turn's Studio context may not be used on the request that carries it.

    The request is not a Studio session, the context names another site than the session's, or
    the conversation belongs to another site or course.
    """


class StudioDocumentsNotAllowed(Exception):
    """Raised when a turn sent from Studio attaches documents or files it may not attach.

    Its course does not let Compose read them, or the turn names no course whose setting could allow them.
    """


class ApprovedPlanGone(Exception):
    """Raised when a turn approves a plan that is not the one waiting for approval in its conversation.

    The plan was never shown there, was approved already, or another message came after it.
    """


class ProviderFailedTurn(Exception):
    """Raised when the AI provider fails a turn. The message is the sentence the user is shown."""


class TurnFailedUnexpectedly(Exception):
    """Raised when a turn fails for a reason that is neither the AI key nor the provider."""


class TurnNotRunning(Exception):
    """Raised when a stop names a turn that is not running for the caller.

    One exception for an unknown turn and another user's: telling them apart would confirm a turn
    to someone who does not own it.
    """
