"""drop completion terms from stored compose events

Revision ID: edf2009efb6a
Revises: c1e66c5257c6
Create Date: 2026-12-07 16:05:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "edf2009efb6a"
down_revision: Union[str, Sequence[str], None] = "c1e66c5257c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# PostgreSQL stores the payload as jsonb and SQLite as JSON text, so each sets the key its own way.
SET_SOURCE = {
    "postgresql": "jsonb_set(payload, '{source}', to_jsonb(CAST(:new AS text)))",
    "sqlite": "json_set(payload, '$.source', :new)",
}


def _relabel_attach_source(old: str, new: str) -> None:
    """Rewrite the ``source`` of stored ``compose.document_attached`` rows from ``old`` to ``new``."""
    set_source = SET_SOURCE[op.get_bind().dialect.name]
    op.execute(
        sa.text(
            f"UPDATE raw_events SET payload = {set_source}"
            " WHERE event_type = 'compose.document_attached' AND payload ->> 'source' = :old"
        ).bindparams(old=old, new=new)
    )


def upgrade() -> None:
    """Delete stored ``compose.completion_served`` rows and relabel the ``completion_request`` attach source.

    The deleted event type is no longer registered. The continuous aggregate's full-range backfill
    runs after migrating (``sparkth migrate``).
    """
    raw_events = sa.table("raw_events", sa.column("event_type", sa.String))
    op.execute(sa.delete(raw_events).where(raw_events.c.event_type == "compose.completion_served"))
    _relabel_attach_source("completion_request", "turn_request")


def downgrade() -> None:
    """Relabel the ``turn_request`` attach source back. The deleted rows cannot be restored."""
    _relabel_attach_source("turn_request", "completion_request")
