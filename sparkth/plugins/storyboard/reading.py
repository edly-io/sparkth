"""Reading the storyboards attached to a chat."""

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.rag import get_readable_document, get_readable_document_ids
from sparkth.plugins.storyboard.constants import STORYBOARD_PLUGIN_NAME
from sparkth.plugins.storyboard.exceptions import StoryboardNotAttached, StoryboardReaderUnavailable
from sparkth.plugins.storyboard.lib.hooks import get_usable_readers
from sparkth.plugins.storyboard.models import StoryboardDocument
from sparkth.plugins.storyboard.types import ReadStoryboard


async def _get_storyboard_row_or_raise(document_id: int, session: AsyncSession) -> StoryboardDocument:
    """Get the storyboard row of a document the author may read.

    Args:
        document_id: The document's id.
        session: The database session.

    Returns:
        The row that ties the document to its storyboard.

    Raises:
        StoryboardNotAttached: When the document is not readable by the author in this chat, is not a storyboard
            document, or has no storyboard row.
    """
    document = await get_readable_document(session, document_id)
    if document is None or document.source != STORYBOARD_PLUGIN_NAME:
        raise StoryboardNotAttached(document_id)
    statement = select(StoryboardDocument).where(col(StoryboardDocument.document_id) == document_id)
    row = (await session.exec(statement)).first()
    if row is None:
        raise StoryboardNotAttached(document_id)
    return row


async def get_attached_storyboards(document_ids: list[int], session: AsyncSession) -> list[ReadStoryboard]:
    """Get the storyboards attached to the chat, each read through the reader of its source.

    - The documents are checked and read in the order given, so the first one that fails decides the error.
    - Anything the reader raises while reading is left to propagate.

    Args:
        document_ids: The ids of the attached documents.
        session: The database session.

    Returns:
        Each storyboard with its reader, in the order of the ids.

    Raises:
        StoryboardNotAttached: When a document is not an attached storyboard of the author.
        StoryboardReaderUnavailable: When the reader of a storyboard is not one the author may use.
    """
    readers = {reader.name: reader for reader in await get_usable_readers()}
    read: list[ReadStoryboard] = []
    for document_id in document_ids:
        row = await _get_storyboard_row_or_raise(document_id, session)
        reader = readers.get(row.reader)
        if reader is None:
            raise StoryboardReaderUnavailable(row.reader)
        read.append(ReadStoryboard(await reader.get_storyboard(row.external_id, document_id), reader))
    return read


async def get_attached_storyboard_ids(session: AsyncSession) -> list[int]:
    """Get the ids of the storyboards attached to the chat that the author may read.

    - Nothing is attached when the context is not limited to a chat's documents.
    - A bound document that is not a storyboard of the author is left out.

    Args:
        session: The database session.

    Returns:
        The ids, in ascending order.
    """
    attached: list[int] = []
    for document_id in sorted(get_readable_document_ids() or ()):
        try:
            await _get_storyboard_row_or_raise(document_id, session)
        except StoryboardNotAttached:
            continue
        attached.append(document_id)
    return attached
