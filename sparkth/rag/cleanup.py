"""RAG cleanup: remove what soft-deleted Documents leave behind: orphaned chunks and stored sections."""

import asyncio
from collections.abc import Collection
from typing import Any

from sqlalchemy import delete
from sqlmodel import col, select

from sparkth.lib.audit import record_event
from sparkth.lib.audit.context import SystemActor
from sparkth.lib.audit.events import AuditChange, AuditOutcome, AuditTarget, RAGChunksPurgedAuditEvent
from sparkth.lib.db import session_scope
from sparkth.lib.documents import Document
from sparkth.lib.log import configure_logging, get_logger
from sparkth.rag.models import DocumentChunk, DocumentChunkLink, StoredDocumentSection

logger = get_logger(__name__)


def _create_audit_snapshot(document_ids: Collection[int], purged_chunk_ids: Collection[int]) -> dict[str, Any]:
    return {"document_ids": sorted(document_ids), "purged_chunk_count": len(purged_chunk_ids)}


async def cleanup_deleted_documents() -> None:
    """Delete chunks orphaned by soft-deleted Documents, and those Documents' stored sections.

    A chunk is only deleted when every Document that references it
    has been soft-deleted (i.e. shared chunks are preserved).

    Cleanup does NOT hard-delete Document rows — that is the responsibility
    of the plugin that owns the document via soft_delete_document().

    A run that removes at least one chunk link or orphaned chunk records a
    ``rag.chunks_purged`` audit event, committed atomically with the purge.
    A run that removes nothing records nothing, so repeat runs over the same
    already-purged documents do not accumulate empty entries.

    This is a system-wide background job: it operates across all users
    intentionally, as orphan cleanup is not scoped per user.
    """
    async with session_scope() as session:
        deleted_ids_result = await session.exec(
            select(Document.id).where(col(Document.is_deleted) == True)  # noqa: E712
        )
        deleted_doc_ids = [doc_id for doc_id in deleted_ids_result.all() if doc_id is not None]

        if not deleted_doc_ids:
            logger.info("No deleted documents found. Nothing to clean up.")
            return

        logger.info("Found %d deleted Documents to process.", len(deleted_doc_ids))

        await session.exec(
            delete(StoredDocumentSection).where(col(StoredDocumentSection.document_id).in_(deleted_doc_ids))
        )

        candidate_result = await session.exec(
            select(DocumentChunkLink.chunk_id).where(col(DocumentChunkLink.document_id).in_(deleted_doc_ids))
        )
        candidate_chunk_ids = set(candidate_result.all())

        orphan_chunk_ids: set[int] = set()

        if candidate_chunk_ids:
            alive_result = await session.exec(
                select(DocumentChunkLink.chunk_id)
                .join(Document, col(DocumentChunkLink.document_id) == col(Document.id))
                .where(
                    col(DocumentChunkLink.chunk_id).in_(candidate_chunk_ids),
                    col(Document.is_deleted) == False,  # noqa: E712
                )
            )
            alive_chunk_ids = set(alive_result.all())
            orphan_chunk_ids = candidate_chunk_ids - alive_chunk_ids

        if orphan_chunk_ids:
            logger.info("%d orphaned chunks will be deleted.", len(orphan_chunk_ids))
        else:
            logger.info("No orphaned chunks found.")

        if candidate_chunk_ids:
            await session.exec(delete(DocumentChunkLink).where(col(DocumentChunkLink.document_id).in_(deleted_doc_ids)))

        if orphan_chunk_ids:
            await session.exec(delete(DocumentChunk).where(col(DocumentChunk.id).in_(orphan_chunk_ids)))

        # Soft-deleted Documents are never hard-deleted here, so they keep matching on
        # every later run. Only a run that actually removed something is evidence of a
        # purge; recording the others would fill the trail with empty repeat entries.
        # candidate_chunk_ids is non-empty exactly when there were links to delete.
        if candidate_chunk_ids:
            # System-actor evidence that the corpus removal happened,
            # committed atomically with the purge itself.
            await record_event(
                session,
                RAGChunksPurgedAuditEvent(
                    outcome=AuditOutcome.SUCCESS,
                    actor=SystemActor(label="rag-cleanup"),
                    target=AuditTarget(type="rag_corpus"),
                    change=AuditChange(old=_create_audit_snapshot(deleted_doc_ids, orphan_chunk_ids)),
                ),
            )
        await session.commit()
        logger.info(
            "Cleanup complete. Deleted %d orphaned chunks.",
            len(orphan_chunk_ids),
        )


if __name__ == "__main__":
    configure_logging()
    asyncio.run(cleanup_deleted_documents())
