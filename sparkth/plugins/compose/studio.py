"""Checks a turn against the Open edX Studio session it is sent from.

This module was generated with LLM (Claude) assistance.
"""

from typing import Any

from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.exceptions import StudioContextRefused, StudioDocumentsNotAllowed
from sparkth.plugins.compose.lib.studio import (
    STUDIO_SESSION_PROVIDERS,
    StudioSessionProvider,
    StudioTurn,
    StudioTurnGrant,
)
from sparkth.plugins.compose.schemas import ChatMessage, ConversationTurnRequest

logger = get_logger(__name__)


def _get_studio_session_or_none() -> tuple[StudioSessionProvider, str] | None:
    """Return the provider that recognises the running request as a Studio session, and the session's site id.

    Returns:
        The provider and the site id, or ``None`` when no provider recognises the request.
    """
    for _plugin, provider in STUDIO_SESSION_PROVIDERS.iter_items():
        site_id = provider.get_site_id()
        if site_id is not None:
            return provider, site_id
    return None


def get_studio_site_id_or_none() -> str | None:
    """Return the id of the Open edX site whose Studio session the running request belongs to.

    Returns:
        The site id, or ``None`` when the request is not a Studio session.
    """
    studio_session = _get_studio_session_or_none()
    return studio_session[1] if studio_session is not None else None


def get_change_set_or_none(studio_turn: StudioTurn | None) -> list[dict[str, Any]] | None:
    """Return every block a turn changed so far, in the form it is stored and sent in.

    Args:
        studio_turn: The Studio turn in progress, or ``None`` for a turn not sent from a Studio page.

    Returns:
        The changes in order, empty when the turn changed nothing, or ``None`` without a Studio turn.
    """
    if studio_turn is None:
        return None
    return [change.model_dump(mode="json") for change in studio_turn.changes]


def get_change_snapshots_or_none(studio_turn: StudioTurn | None) -> dict[str, Any] | None:
    """Return what the tools kept about a turn's changes for themselves, in the form it is stored in.

    Args:
        studio_turn: The Studio turn in progress, or ``None`` for a turn not sent from a Studio page.

    Returns:
        The records by usage key, or ``None`` when the tools kept none.
    """
    if studio_turn is None or not studio_turn.snapshots:
        return None
    return dict(studio_turn.snapshots)


def _has_attachment(message: ChatMessage) -> bool:
    """Say whether a message carries anything besides text, such as a document or an image."""
    if isinstance(message.content, str):
        return False
    return any(not isinstance(block, dict) or block.get("type") != "text" for block in message.content)


def _attaches_documents(request: ConversationTurnRequest) -> bool:
    """Say whether a turn attaches documents, uploaded files, or content that is not text."""
    return bool(request.document_ids or request.files) or any(map(_has_attachment, request.messages))


async def authorize_studio_turn(
    request: ConversationTurnRequest, user_id: int, session: AsyncSession
) -> StudioTurnGrant | None:
    """Check a turn against the Studio session it is sent from, and return what that session grants it.

    A turn that carries a Studio context must come from a Studio session of the site the context
    names. The session's plugin then checks the session and the course, and its answer decides
    whether the turn may attach documents. A turn that names no course may attach none.

    Args:
        request: The turn's request.
        user_id: The id of the user sending the turn.
        session: The database session the check reads through.

    Returns:
        What the session grants the turn, or ``None`` when the request is not a Studio session.

    Raises:
        StudioContextRefused: The turn carries a context and is not a Studio session, or the
            context names another site than the session's.
        StudioDocumentsNotAllowed: The turn attaches documents in a course that switched them off, or
            without naming a course.
    """
    studio_session = _get_studio_session_or_none()
    context = request.context
    if studio_session is None:
        if context is not None:
            logger.warning("Refused a Studio context from user %s outside a Studio session", user_id)
            raise StudioContextRefused(_("A course context can only be sent from Open edX Studio."))
        return None

    provider, site_id = studio_session
    if context is not None and context.site_id != site_id:
        logger.warning("Refused a Studio context of another site from user %s of site %s", user_id, site_id)
        raise StudioContextRefused(_("This course context belongs to another Open edX site."))

    grant = await provider.authorize_turn(site_id, context, user_id, session)
    if context is None and _attaches_documents(request):
        # Whether documents may be read is a course's setting, so a turn that names no course gets none.
        raise StudioDocumentsNotAllowed(_("Attachments need a course. Send your message from a course page in Studio."))
    if not grant.allows_documents and _attaches_documents(request):
        raise StudioDocumentsNotAllowed(
            _("Documents are switched off for this course. Remove the attachments and send your message again.")
        )
    return grant
