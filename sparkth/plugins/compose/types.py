"""Value objects the compose service returns.

These carry what a service call did, separate from the SQLModel rows in
:mod:`sparkth.plugins.compose.models` and the request/response bodies in
:mod:`sparkth.plugins.compose.schemas`.
"""

from dataclasses import dataclass

from sparkth.lib.documents import Document
from sparkth.plugins.compose.lib.studio import StudioTurnContext
from sparkth.plugins.compose.models import ConversationAttachment


@dataclass(frozen=True)
class AttachOutcome:
    """What one request's ``document_ids`` did.

    ``created`` holds only the attachments this call wrote: attaching is upsert-safe, so a
    document already in play is not a new action.
    """

    created: list[ConversationAttachment]
    requested_count: int
    skipped_count: int


@dataclass(frozen=True)
class ConversationDocuments:
    """A conversation's attachments, split by whether chat can actually read them."""

    ready: list[Document]
    unusable: list[Document]


@dataclass(frozen=True)
class StudioPlacement:
    """Where in Open edX Studio a turn is sent from, which its conversation is then held at.

    Attributes:
        site_id: The id of the site the turn's Studio session belongs to.
        context: The course, page and blocks the turn names, or ``None`` when it names no course.
    """

    site_id: str
    context: StudioTurnContext | None
