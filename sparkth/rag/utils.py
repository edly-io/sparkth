"""RAG utility functions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.db import session_scope
from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.log import get_logger
from sparkth.rag.models import DocumentChunk, DocumentChunkLink, StoredDocumentSection
from sparkth.rag.types import DocumentSection

logger = get_logger(__name__)


def get_asset(file_name: str, file_extension: str) -> str | dict[str, Any]:
    """Read a file from sparkth/rag/assets and return its contents.

    Returns a str for .txt files and a dict for .json files.
    """
    ext = file_extension.lstrip(".")
    path = Path(__file__).parent / "assets" / f"{file_name}.{ext}"

    with path.open() as f:
        if ext == "txt":
            content = f.read()
        elif ext == "json":
            content = json.load(f)
        else:
            raise ValueError(f"Unsupported asset extension: {file_extension}")

    return content


async def _fetch_document(session: AsyncSession, document_id: int) -> Document | None:
    """Return the Document if it exists and is not deleted."""
    result = await session.exec(
        select(Document).where(
            col(Document.id) == document_id,
            col(Document.is_deleted) == False,  # noqa: E712
        )
    )
    return result.first()


async def get_rag_ingested_document_structure(document_id: int) -> list[DocumentSection]:
    """Return ordered section metadata generated from the ingested RAG chunks.

    Sections are ordered by the minimum chunk id within each (chapter, section,
    subsection) group. This preserves document insertion order, so position_index
    reliably reflects the section's position in the original document.

    A ready document's chunks never change, so its sections are stored the first time they are
    read and read back from there afterwards. A document that isn't ready yet is read from its
    chunks every time.

    Returns an empty list when the document does not exist.
    """
    async with session_scope() as session:
        document = await _fetch_document(session, document_id)
        if document is None:
            return []

        stored = (
            await session.exec(
                select(StoredDocumentSection)
                .where(col(StoredDocumentSection.document_id) == document_id)
                .order_by(col(StoredDocumentSection.position_index))
            )
        ).all()
        if stored:
            return [
                DocumentSection(
                    source_name=document.name,
                    chapter=row.chapter,
                    section=row.section,
                    subsection=row.subsection,
                    chunk_count=row.chunk_count,
                    position_index=row.position_index,
                )
                for row in stored
            ]

        result = await session.exec(
            select(
                col(DocumentChunk.chapter),
                col(DocumentChunk.section),
                col(DocumentChunk.subsection),
                func.count().label("chunk_count"),
            )
            .join(DocumentChunkLink, col(DocumentChunk.id) == col(DocumentChunkLink.chunk_id))
            .where(
                col(DocumentChunkLink.document_id) == document_id,
            )
            .group_by(
                col(DocumentChunk.chapter),
                col(DocumentChunk.section),
                col(DocumentChunk.subsection),
            )
            .order_by(func.min(col(DocumentChunk.id)))
        )
        sections = [
            DocumentSection(
                source_name=document.name,
                chapter=row[0],
                section=row[1],
                subsection=row[2],
                chunk_count=row[3],
                position_index=index,
            )
            for index, row in enumerate(result.all())
        ]

        if document.status == DocumentStatus.READY and sections:
            session.add_all(
                StoredDocumentSection(
                    document_id=document_id,
                    position_index=section.position_index,
                    chapter=section.chapter,
                    section=section.section,
                    subsection=section.subsection,
                    chunk_count=section.chunk_count,
                )
                for section in sections
            )
            try:
                await session.commit()
            except IntegrityError as exc:
                # Most likely another read stored the same sections first; the next read uses theirs.
                await session.rollback()
                logger.warning("Couldn't store the sections of document_id=%s: %s", document_id, exc)
        return sections
