"""Attaching storyboards to an author's documents by their links."""

from typing import cast

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.documents import Document, DocumentStatus, create_document, update_document_status
from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.plugins.storyboard.constants import STORYBOARD_PLUGIN_NAME
from sparkth.plugins.storyboard.enums import AttachLinkError
from sparkth.plugins.storyboard.lib.exceptions import (
    StoryboardFormatNotSupported,
    StoryboardNotReadable,
    StoryboardSourceNotConnected,
)
from sparkth.plugins.storyboard.lib.hooks import StoryboardReader, get_usable_readers
from sparkth.plugins.storyboard.models import StoryboardDocument
from sparkth.plugins.storyboard.schemas import (
    AttachedStoryboard,
    AttachStoryboardsResponse,
    StoryboardLinkError,
)

logger = get_logger(__name__)


def _get_reader_and_external_id_or_none(
    readers: list[StoryboardReader], link: str
) -> tuple[StoryboardReader, str] | None:
    """Get the first reader that recognises the link, with the document's id in its source.

    Args:
        readers: The readers the author may use, in hook order.
        link: The pasted link.

    Returns:
        The reader and the document's id in its source, or None when no reader recognises the link.
    """
    for reader in readers:
        external_id = reader.get_external_id_or_none(link)
        if external_id is not None:
            return reader, external_id
    return None


async def _get_storyboard_document_or_none(
    user_id: int, reader: StoryboardReader, external_id: str, session: AsyncSession
) -> StoryboardDocument | None:
    """Get the row that attached the author's storyboard from the source.

    Args:
        user_id: The author.
        reader: The reader of the source.
        external_id: The storyboard's id in the source.
        session: The database session.

    Returns:
        The row, or None when the author never attached it.
    """
    statement = select(StoryboardDocument).where(
        col(StoryboardDocument.user_id) == user_id,
        col(StoryboardDocument.reader) == reader.name,
        col(StoryboardDocument.external_id) == external_id,
    )
    return (await session.exec(statement)).first()


async def _attach_storyboard(
    user_id: int, reader: StoryboardReader, external_id: str, title: str, session: AsyncSession
) -> Document:
    """Attach a storyboard as a ready document, reusing the author's document for it and renaming it to the title.

    Args:
        user_id: The author.
        reader: The reader of the source.
        external_id: The storyboard's id in the source.
        title: The storyboard's current title.
        session: The database session; nothing is committed.

    Returns:
        The document that stands for the storyboard.
    """
    row = await _get_storyboard_document_or_none(user_id, reader, external_id, session)
    if row is not None:
        document = cast(Document, await session.get(Document, row.document_id))
        document.name = title
        session.add(document)
        return document
    document = await create_document(session, user_id, title, None, STORYBOARD_PLUGIN_NAME)
    document_id = cast(int, document.id)
    await update_document_status(session, document_id, DocumentStatus.READY)
    session.add(
        StoryboardDocument(user_id=user_id, document_id=document_id, reader=reader.name, external_id=external_id)
    )
    return document


async def _attach_link(
    user_id: int, link: str, readers: list[StoryboardReader], session: AsyncSession
) -> AttachedStoryboard | StoryboardLinkError:
    """Attach one link, or say why it cannot be.

    Args:
        user_id: The author.
        link: The pasted link.
        readers: The readers the author may use, in hook order.
        session: The database session; nothing is committed.

    Returns:
        The attached storyboard, or the reason the link was not attached.
    """
    match = _get_reader_and_external_id_or_none(readers, link)
    if match is None:
        return StoryboardLinkError(
            link=link, error=AttachLinkError.NOT_RECOGNISED, readers=[_(reader.label) for reader in readers]
        )
    reader, external_id = match
    try:
        title = await reader.get_title(external_id)
    except StoryboardSourceNotConnected:
        logger.warning("Storyboard reader '%s' is not connected for user %s", reader.name, user_id)
        return StoryboardLinkError(link=link, error=AttachLinkError.SOURCE_NOT_CONNECTED, source=_(reader.label))
    except StoryboardNotReadable:
        logger.warning("Storyboard '%s' of reader '%s' is not readable for user %s", external_id, reader.name, user_id)
        return StoryboardLinkError(link=link, error=AttachLinkError.NOT_READABLE, source=_(reader.label))
    except StoryboardFormatNotSupported:
        logger.warning(
            "Storyboard '%s' of reader '%s' is not in a supported format for user %s", external_id, reader.name, user_id
        )
        return StoryboardLinkError(link=link, error=AttachLinkError.FORMAT_NOT_SUPPORTED, source=_(reader.label))
    document = await _attach_storyboard(user_id, reader, external_id, title, session)
    return AttachedStoryboard(id=cast(int, document.id), name=document.name, source=STORYBOARD_PLUGIN_NAME)


async def attach_storyboard_links(user_id: int, links: list[str], session: AsyncSession) -> AttachStoryboardsResponse:
    """Attach the storyboards that pasted links point to, each as a ready document of the author.

    - A link that fails never stops the others; it is reported with its reason.
    - A link repeated in the request is handled once, and a document attached before is reused and renamed.

    Args:
        user_id: The author the documents belong to.
        links: The pasted links, already stripped.
        session: The database session; it is committed once all links are handled.

    Returns:
        The documents attached and the links that were not, each in first-seen order.
    """
    readers = await get_usable_readers()
    documents: dict[int, AttachedStoryboard] = {}
    errors: list[StoryboardLinkError] = []
    for link in dict.fromkeys(links):
        result = await _attach_link(user_id, link, readers, session)
        if isinstance(result, StoryboardLinkError):
            errors.append(result)
        else:
            documents[result.id] = result
    await session.commit()
    return AttachStoryboardsResponse(documents=list(documents.values()), errors=errors)


async def delete_storyboard_document(session: AsyncSession, document: Document) -> None:
    """Delete the storyboard row of a document that is being deleted, within the deleting transaction.

    Args:
        session: The session of the deleting transaction; nothing is committed.
        document: The document being deleted.
    """
    statement = select(StoryboardDocument).where(col(StoryboardDocument.document_id) == document.id)
    for row in (await session.exec(statement)).all():
        await session.delete(row)
    await session.flush()
