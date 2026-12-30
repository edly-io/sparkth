"""RAG pipeline utilities for Google Drive file processing."""

import asyncio
import ctypes
import gc
import hashlib
import sys
from datetime import datetime, timezone
from typing import NamedTuple

import httpx
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.analytics import emit_event
from sparkth.lib.db import session_scope
from sparkth.lib.documents import (
    Document,
    DocumentStatus,
    create_document,
    soft_delete_document,
    update_document_status,
)
from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.lib.rag import (
    ScannedPDFError,
    UnsupportedFileTypeError,
    copy_document_chunk_links,
    ingest_document,
)
from sparkth.plugins.googledrive.analytics.events import DocumentOutcome, GoogleDriveDocumentProcessed
from sparkth.plugins.googledrive.client import GoogleDriveClient
from sparkth.plugins.googledrive.config import get_googledrive_settings
from sparkth.plugins.googledrive.constants import GOOGLE_DRIVE_PLUGIN_NAME
from sparkth.plugins.googledrive.exceptions import GoogleDriveAPIError
from sparkth.plugins.googledrive.models import DriveFile, DriveFolder

logger = get_logger(__name__)


async def soft_delete_drive_file(session: AsyncSession, drive_file: DriveFile) -> None:
    """Soft-delete a DriveFile and its linked Document, if any.

    Soft-deleting the Document is what lets the RAG cleanup job
    (sparkth.rag.cleanup.cleanup_deleted_documents) collect the file's orphaned
    chunks. Chunks still linked to another live document are preserved by that
    job's reference counting. Flushes but does not commit; the caller owns the
    transaction.
    """
    drive_file.soft_delete()
    session.add(drive_file)
    await session.flush()
    if drive_file.document_id is not None:
        await soft_delete_document(session, drive_file.document_id)


def _resolve_filename(drive_file: DriveFile) -> str:
    """Return the effective filename, converting Google-native types to .pdf."""
    filename = drive_file.name
    mime_type = drive_file.mime_type or ""
    if mime_type in GoogleDriveClient.EXPORT_MIME_MAP:
        if not filename.lower().endswith(".pdf"):
            filename = f"{filename}.pdf"
    return filename


async def _download_file(access_token: str, drive_file: DriveFile) -> bytes:
    """Download a file's content from Google Drive."""
    async with GoogleDriveClient(access_token) as client:
        return await client.download_file(
            drive_file.drive_file_id,
            mime_type=drive_file.mime_type,
        )


async def _find_ready_duplicate_document_id(
    session: AsyncSession,
    user_id: int,
    drive_file: DriveFile,
    content_hash: str,
) -> int | None:
    """Return the document_id of an existing READY duplicate file, or None.

    Finds another DriveFile (same user, same content hash, not deleted, different id)
    whose Document is READY, indicating the content is already ingested.
    """
    result = await session.exec(
        select(Document.id)
        .join(DriveFile, col(DriveFile.document_id) == col(Document.id))
        .where(
            col(DriveFile.user_id) == user_id,
            col(DriveFile.content_hash) == content_hash,
            col(DriveFile.id) != drive_file.id,
            col(DriveFile.is_deleted) == False,  # noqa: E712
            col(Document.status) == DocumentStatus.READY,
        )
    )
    return result.first()


async def _reject_if_oversized(
    session: AsyncSession,
    document_id: int,
    size_bytes: int,
    filename: str,
    limit_mb: int,
) -> bool:
    """Mark the document FAILED and return True if size_bytes exceeds the limit; else return False."""
    if size_bytes <= limit_mb * 1024 * 1024:
        return False
    logger.warning(
        "Skipping '%s': size %d bytes exceeds INGESTION_MAX_FILE_SIZE_MB=%d.",
        filename,
        size_bytes,
        limit_mb,
    )
    await update_document_status(
        session,
        document_id,
        DocumentStatus.FAILED,
        f"File too large for RAG ingestion (limit: {limit_mb} MB)",
    )
    await session.commit()
    return True


class IngestOutcome(NamedTuple):
    """How ``_ingest_drive_file`` ended without raising."""

    outcome: DocumentOutcome
    size_bytes: int | None
    chunk_count: int = 0


async def _ingest_drive_file(
    drive_file: DriveFile,
    user_id: int,
    access_token: str,
    session: AsyncSession,
    filename: str,
    document_id: int,
) -> IngestOutcome:
    """Download, guard, dedup-check, and ingest one Drive file (the happy path).

    Sets PROCESSING/READY status on the Document and may early-return after a
    size guard or a duplicate match. Commits before the download and before the
    ingest, so ``session`` holds no database connection during either. Returns how
    it ended; raises on failures ``_process_single_file`` maps to FAILED.
    """
    settings = get_googledrive_settings()
    limit_mb = settings.INGESTION_MAX_FILE_SIZE_MB

    await update_document_status(session, document_id, DocumentStatus.PROCESSING)
    await session.commit()

    if drive_file.size is not None and await _reject_if_oversized(
        session, document_id, drive_file.size, filename, limit_mb
    ):
        return IngestOutcome(DocumentOutcome.TOO_LARGE, drive_file.size)

    file_bytes = await _download_file(access_token, drive_file)
    if await _reject_if_oversized(session, document_id, len(file_bytes), filename, limit_mb):
        return IngestOutcome(DocumentOutcome.TOO_LARGE, len(file_bytes))

    content_hash = hashlib.sha256(file_bytes).hexdigest()
    drive_file.content_hash = content_hash
    session.add(drive_file)
    await session.flush()

    duplicate_document_id = await _find_ready_duplicate_document_id(session, user_id, drive_file, content_hash)
    if duplicate_document_id is not None:
        await copy_document_chunk_links(session, duplicate_document_id, document_id)
        await update_document_status(session, document_id, DocumentStatus.READY)
        await session.commit()
        logger.info(
            "Duplicate document '%s' (hash=%s) — linked to existing chunks.",
            filename,
            content_hash[:12],
        )
        return IngestOutcome(DocumentOutcome.DUPLICATE, len(file_bytes))

    # Persist the hash and end the transaction before the slow ingest.
    await session.commit()
    result = await ingest_document(filename, file_bytes, document_id)
    await update_document_status(session, document_id, DocumentStatus.READY)
    await session.commit()
    logger.info(
        "RAG processing complete for '%s': %d new chunks stored, %d reused.",
        filename,
        result.new_chunks,
        result.reused_chunks,
    )
    return IngestOutcome(DocumentOutcome.INGESTED, len(file_bytes), result.new_chunks + result.reused_chunks)


async def _process_single_file(
    drive_file: DriveFile,
    user_id: int,
    access_token: str,
    session: AsyncSession,
    started_at: datetime | None = None,
) -> None:
    """Process one Drive file: run the ingestion pipeline and map failures to DocumentStatus.

    Owns Drive concerns only (Document status lifecycle + error translation). The actual
    download/ingest pipeline lives in _ingest_drive_file; chunking/storage is
    delegated to sparkth.lib.rag.ingest_document. Records how it ended as
    ``GoogleDriveDocumentProcessed``. ``started_at`` is the sync run's start, for
    ``seconds_to_final``; defaults to now.
    """
    started_at = started_at or datetime.now(timezone.utc)
    filename = _resolve_filename(drive_file)
    log_name = drive_file.name or filename

    file_id = drive_file.id
    if file_id is None:
        logger.error("Cannot process file '%s' without a database ID.", log_name)
        return

    if drive_file.document_id is None:
        doc = await create_document(session, user_id, filename, drive_file.mime_type, GOOGLE_DRIVE_PLUGIN_NAME)
        drive_file.document_id = doc.id
        session.add(drive_file)
        await session.flush()

    assert drive_file.document_id is not None
    document_id: int = drive_file.document_id

    mime_type, drive_size = drive_file.mime_type, drive_file.size  # expunge_all detaches it
    try:
        ingested = await _ingest_drive_file(drive_file, user_id, access_token, session, filename, document_id)
    except UnsupportedFileTypeError:
        ingested = IngestOutcome(DocumentOutcome.UNSUPPORTED_TYPE, drive_size)
        logger.warning("RAG processing rejected unsupported file type '%s'", log_name)
        await update_document_status(session, document_id, DocumentStatus.FAILED, _("Unsupported file type"))
        await session.commit()
    except ScannedPDFError:
        ingested = IngestOutcome(DocumentOutcome.SCANNED_PDF, drive_size)
        logger.warning("RAG processing rejected scanned PDF '%s'", log_name)
        await update_document_status(session, document_id, DocumentStatus.FAILED, str(ScannedPDFError.USER_MESSAGE))
        await session.commit()
    except GoogleDriveAPIError as e:
        ingested = IngestOutcome(DocumentOutcome.DRIVE_ERROR, drive_size)
        logger.error("RAG processing failed for '%s': %s", log_name, e)
        await update_document_status(session, document_id, DocumentStatus.FAILED, _("Google Drive error"))
        await session.commit()
    except (httpx.ConnectError, httpx.TimeoutException) as e:
        ingested = IngestOutcome(DocumentOutcome.DRIVE_ERROR, drive_size)
        logger.error("RAG processing failed for '%s': %s", log_name, e)
        await update_document_status(session, document_id, DocumentStatus.FAILED, _("Could not reach Google Drive"))
        await session.commit()
    except httpx.HTTPStatusError as e:
        ingested = IngestOutcome(DocumentOutcome.DRIVE_ERROR, drive_size)
        logger.error("RAG processing failed for '%s': %s", log_name, e)
        await update_document_status(
            session,
            document_id,
            DocumentStatus.FAILED,
            f"Google Drive returned {e.response.status_code}",
        )
        await session.commit()
    except (RuntimeError, ValueError, OSError) as e:
        ingested = IngestOutcome(DocumentOutcome.FAILED, drive_size)
        logger.error("RAG processing failed for '%s': %s", log_name, e)
        await update_document_status(session, document_id, DocumentStatus.FAILED, _("Processing failed"))
        await session.commit()
    except IntegrityError:
        ingested = IngestOutcome(DocumentOutcome.FAILED, drive_size)
        logger.error("RAG processing failed for '%s': database integrity error", log_name)
        await session.rollback()
        await session.refresh(drive_file)
        await update_document_status(session, document_id, DocumentStatus.FAILED, _("Database integrity error"))
        await session.commit()
    except Exception as exc:
        ingested = IngestOutcome(DocumentOutcome.FAILED, drive_size)
        # Deliberate lifecycle backstop, not lazy catching: PROCESSING was committed
        # before ingestion, and later syncs skip in-flight documents, so any unexpected
        # error escaping here would wedge the document in PROCESSING forever. The
        # folder-level gather only logs — it cannot fix the status. Roll back the
        # partial work, record the failure, and swallow (fully handled here).
        logger.exception("Unexpected error while processing '%s': %s", log_name, exc)
        await session.rollback()
        await update_document_status(session, document_id, DocumentStatus.FAILED, _("Processing failed"))
        await session.commit()
    finally:
        session.expunge_all()
        gc.collect()

    # Nothing records when the final status landed; the seam's clock is that moment.
    finished_at = datetime.now(timezone.utc)
    event = GoogleDriveDocumentProcessed(
        actor_id=str(user_id),
        document_id=document_id,
        outcome=ingested.outcome,
        mime_type=mime_type,
        size_bytes=ingested.size_bytes,
        chunk_count=ingested.chunk_count,
        seconds_to_final=max(0, round((finished_at - started_at).total_seconds())),
    )
    # Awaited outside every guard and after the final status commit: a failed write propagates
    # to process_folder_rag's gather log (its traceback names the emit) and can't change the status.
    await emit_event(
        event.event_type,
        event.version,
        event.to_dict()["payload"],
        actor_id=str(user_id),
        occurred_at=finished_at,
    )


async def _process_with_semaphore(
    drive_file: DriveFile,
    user_id: int,
    access_token: str,
    semaphore: asyncio.Semaphore,
    started_at: datetime | None = None,
) -> None:
    """Process one file with semaphore-based concurrency control.

    Re-fetches the DriveFile inside the per-file session: the caller's
    instances come from a session that is already closed, and a detached
    instance cannot be refreshed or flushed here.
    """
    async with semaphore:
        async with session_scope() as file_session:
            result = await file_session.exec(select(DriveFile).where(col(DriveFile.id) == drive_file.id))
            bound_file = result.first()
            if bound_file is None:
                logger.warning("Drive file %s disappeared before RAG processing.", drive_file.id)
                return
            await _process_single_file(bound_file, user_id, access_token, file_session, started_at=started_at)
        gc.collect()
        if sys.platform == "linux":
            try:
                ctypes.CDLL("libc.so.6").malloc_trim(0)
            except OSError, AttributeError:
                pass


async def process_folder_rag(
    folder_id: int,
    user_id: int,
    access_token: str,
) -> None:
    """Run the RAG pipeline for all supported files in a synced folder."""
    started_at = datetime.now(timezone.utc)
    async with session_scope() as session:
        folder_result = await session.exec(select(DriveFolder).where(DriveFolder.id == folder_id))
        folder = folder_result.first()
        if folder is None:
            logger.warning("process_folder_rag: folder %d not found.", folder_id)
            return

        files_result = await session.exec(
            select(DriveFile).where(
                col(DriveFile.folder_id) == folder_id,
                col(DriveFile.is_deleted) == False,  # noqa: E712
            )
        )
        files = files_result.all()

        if not files:
            return

        doc_ids = [f.document_id for f in files if f.document_id is not None]
        already_done_ids: set[int] = set()
        if doc_ids:
            done_result = await session.exec(
                select(Document.id).where(
                    col(Document.id).in_(doc_ids),
                    col(Document.status).in_([DocumentStatus.READY, DocumentStatus.PROCESSING]),
                )
            )
            already_done_ids = {did for did in done_result.all() if did is not None}

    pending_files = [f for f in files if f.document_id is None or f.document_id not in already_done_ids]

    if not pending_files:
        return

    semaphore = asyncio.Semaphore(get_googledrive_settings().INGESTION_CONCURRENCY)
    pending_with_names = [(df, df.name) for df in pending_files]
    tasks = [_process_with_semaphore(df, user_id, access_token, semaphore, started_at) for df, _ in pending_with_names]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    for i, task_result in enumerate(results):
        if isinstance(task_result, BaseException):
            _drive_file, file_name = pending_with_names[i]
            logger.error(
                "RAG processing failed for '%s': %s",
                file_name,
                task_result,
                exc_info=task_result,
            )
    errors = [r for r in results if isinstance(r, BaseException)]
    if errors:
        logger.warning(
            "RAG processing for folder '%s': %d/%d files had errors.",
            folder.drive_folder_name,
            len(errors),
            len(pending_files),
        )
