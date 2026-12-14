"""Read access to the audit trail: filtered, paginated listing, an object's history, and streamed export.

Reads never touch the append-only guard. Listing is not itself recorded; an
export is, before it streams, so bulk reads of the trail leave a trace (NIST AU-9).
"""

import csv
import io
import json
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import String, and_, cast, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import SelectOfScalar

from sparkth.core.models.user import User
from sparkth.core.permissions.models import Group
from sparkth.lib.audit import record_event_now, scrub_error_detail
from sparkth.lib.audit.context import UserActor
from sparkth.lib.audit.events import AuditChange, AuditExportedAuditEvent, AuditOutcome, AuditTarget
from sparkth.lib.audit.hooks import AUDIT_EVENTS
from sparkth.lib.db import session_scope
from sparkth.lib.log import get_logger
from sparkth.lib.models import AuditEvent
from sparkth.services.audit.constants import CSV_BOM, EXPORT_BATCH_SIZE, FORMULA_PREFIXES
from sparkth.services.audit.enums import ExportFormat
from sparkth.services.audit.exceptions import AuditEventNotFound
from sparkth.services.audit.schemas import (
    AuditEventExportQuery,
    AuditEventPage,
    AuditEventQuery,
    AuditEventRecord,
    AuditEventSummary,
    AuditHistoryEvent,
    AuditHistoryPage,
    AuditHistoryQuery,
)

logger = get_logger(__name__)

CSV_COLUMNS = list(AuditEventRecord.model_fields)

# Filters that match a column of the same name exactly; the time range is the only other kind.
_EXACT_FILTERS = AuditEventQuery.model_fields.keys() - {"from_", "to"}


def _select(query: AuditEventQuery) -> SelectOfScalar[AuditEvent]:
    statement = select(AuditEvent).filter_by(**query.model_dump(include=_EXACT_FILTERS, exclude_none=True))
    if query.from_ is not None:
        statement = statement.where(col(AuditEvent.occurred_at) >= query.from_)
    if query.to is not None:
        statement = statement.where(col(AuditEvent.occurred_at) <= query.to)
    return statement


def _create_audit_snapshot(query: AuditEventExportQuery) -> dict[str, Any]:
    return {
        "format": query.export_format.value,
        "filters": query.model_dump(mode="json", by_alias=True, exclude_none=True, exclude={"export_format"}),
    }


def _csv_cell(value: Any) -> Any:
    """Render one CSV cell, quoting a string a spreadsheet would run as a formula (CWE-1236)."""
    if isinstance(value, dict):
        return json.dumps(value)
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def _render(records: list[AuditEventRecord], export_format: ExportFormat) -> str:
    if export_format is ExportFormat.JSONL:
        return "".join(record.model_dump_json() + "\n" for record in records)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for record in records:
        writer.writerow(_csv_cell(value) for value in record.model_dump(mode="json").values())
    return buffer.getvalue()


async def _read_rows(
    session: AsyncSession, query: AuditEventQuery, *, limit: int, before_id: int | None
) -> tuple[list[AuditEvent], int | None]:
    """Return up to ``limit`` rows older than ``before_id``, newest id first, and the next cursor."""
    statement = _select(query)
    if before_id is not None:
        statement = statement.where(col(AuditEvent.id) < before_id)
    rows = list((await session.exec(statement.order_by(col(AuditEvent.id).desc()).limit(limit + 1))).all())
    page = rows[:limit]
    return page, page[-1].id if len(rows) > limit else None


async def list_events(
    session: AsyncSession, query: AuditEventQuery, *, limit: int, before_id: int | None = None
) -> AuditEventPage:
    """Return up to ``limit`` event summaries matching ``query``, most recently recorded first.

    Orders and pages by row id (keyset) rather than offset, so a page stays stable while
    new events are appended. ``next_before_id`` is ``None`` on the last page. Read one
    event in full with :func:`get_event`.
    """
    rows, next_before_id = await _read_rows(session, query, limit=limit, before_id=before_id)
    return AuditEventPage(items=[AuditEventSummary.model_validate(row) for row in rows], next_before_id=next_before_id)


async def get_audit_history(query: AuditHistoryQuery, session: AsyncSession) -> AuditHistoryPage:
    """Read one page of an object's history, newest first.

    Args:
        query: The object, the listing's other filters, and the page to read.
        session: The database session to read through.

    Returns:
        The page's events with their values before and after, and the cursor for the next page,
        which is None on the last page.
    """
    statement = _select_history(query)
    if query.before_id is not None:
        statement = statement.where(col(AuditEvent.id) < query.before_id)
    # One row more than the page shows: getting it means there is another page.
    found = list((await session.exec(statement.order_by(col(AuditEvent.id).desc()).limit(query.limit + 1))).all())
    rows = found[: query.limit]
    next_before_id = rows[-1].id if len(found) > query.limit else None
    labels = await _get_target_labels(rows, session)
    items = [
        AuditHistoryEvent.model_validate(row).model_copy(
            update={"target_label": labels.get((row.target_type, row.target_id))}
        )
        for row in rows
    ]
    return AuditHistoryPage(items=items, next_before_id=next_before_id)


def _select_history(query: AuditHistoryQuery) -> SelectOfScalar[AuditEvent]:
    """Select the events of an object's history that pass the listing's other filters.

    An event belongs to the history when it targets the object, or when its snapshot names the object
    under the key ``<target_type>_id``. A snapshot id is compared as text, so a number matches too.

    Args:
        query: The object and the listing's other filters.

    Returns:
        The statement that selects those events, in no set order.
    """
    snapshot_key = f"{query.target_type}_id"
    # The listing's own target filter would keep only the events that target the object, so it is left out.
    return _select(query.model_copy(update={"target_type": None, "target_id": None})).where(
        or_(
            and_(col(AuditEvent.target_type) == query.target_type, col(AuditEvent.target_id) == query.target_id),
            # SQLite reads a JSON number back as a number, so the cast makes 42 and "42" compare alike.
            cast(col(AuditEvent.old_values)[snapshot_key].as_string(), String) == query.target_id,
            cast(col(AuditEvent.new_values)[snapshot_key].as_string(), String) == query.target_id,
        )
    )


async def _get_target_labels(rows: list[AuditEvent], session: AsyncSession) -> dict[tuple[str | None, str | None], str]:
    """Get the label of each person and group that ``rows`` target.

    The label is the target's name. A person who has since been removed keeps theirs; a deleted group has none.

    Args:
        rows: The events to label the targets of.
        session: The database session to read through.

    Returns:
        Each label, keyed by the target's type and id.
    """
    labels: dict[tuple[str | None, str | None], str] = {}
    for target_type, model in (("user", User), ("group", Group)):
        ids = {
            int(target_id)
            for row in rows
            if row.target_type == target_type
            and (target_id := row.target_id)
            and target_id.isascii()
            and target_id.isdecimal()
        }
        if ids:
            named = await session.exec(select(model.id, model.name).where(col(model.id).in_(ids)))
            labels.update({(target_type, str(named_id)): name for named_id, name in named.all()})
    return labels


async def get_event(session: AsyncSession, event_id: int) -> AuditEventRecord:
    """Return the event with ``event_id`` in full; raise ``AuditEventNotFound`` if there is none."""
    row = await session.get(AuditEvent, event_id)
    if row is None:
        raise AuditEventNotFound(f"Audit event {event_id} not found")
    return AuditEventRecord.model_validate(row)


def list_categories() -> list[str]:
    """Return the categories of every registered audit event type, sorted.

    Read from the ``AUDIT_EVENTS`` registry, so a category a plugin registers is
    offered as soon as its event types are.
    """
    return sorted({event_cls.event_type.partition(".")[0] for event_cls in AUDIT_EVENTS.iter_values()})


def _export_event(
    actor: UserActor, query: AuditEventExportQuery, outcome: AuditOutcome, error_detail: str | None = None
) -> AuditExportedAuditEvent:
    return AuditExportedAuditEvent(
        outcome=outcome,
        actor=actor,
        target=AuditTarget(type="audit_events"),
        change=AuditChange(new=_create_audit_snapshot(query)),
        error_detail=error_detail,
    )


async def record_export(actor: UserActor, query: AuditEventExportQuery) -> None:
    """Commit ``audit.exported`` for ``actor`` before any row leaves the system.

    Fail-closed: if the record cannot be written the error propagates and the
    export never starts.
    """
    await record_event_now(_export_event(actor, query, AuditOutcome.SUCCESS))


async def export_lines(actor: UserActor, query: AuditEventExportQuery) -> AsyncIterator[str]:
    """Stream every event matching ``query``, most recently recorded first, as CSV or JSON Lines.

    The CSV starts with a UTF-8 byte-order mark so spreadsheets detect the encoding;
    JSON Lines carries none. Fetches ``EXPORT_BATCH_SIZE`` rows at a time, each batch in a session of its
    own that closes before the batch is sent, so a slow client never holds a pool
    connection. The keyset cursor carries the position from one batch to the next.
    A batch that cannot be read cuts the file short, so it is recorded as a failed
    ``audit.exported`` for ``actor`` before the error propagates.
    """
    if query.export_format is ExportFormat.CSV:
        yield CSV_BOM + ",".join(CSV_COLUMNS) + "\r\n"
    before_id: int | None = None
    while True:
        try:
            async with session_scope() as session:
                rows, next_before_id = await _read_rows(session, query, limit=EXPORT_BATCH_SIZE, before_id=before_id)
                records = [AuditEventRecord.model_validate(row) for row in rows]
        except SQLAlchemyError as exc:
            logger.exception("Audit export by user %s failed before id %s", actor.id, before_id)
            await record_event_now(_export_event(actor, query, AuditOutcome.FAILURE, scrub_error_detail(exc)))
            raise
        yield _render(records, query.export_format)
        if next_before_id is None:
            return
        before_id = next_before_id
