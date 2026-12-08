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

# PostgreSQL stores the payload as jsonb and SQLite as JSON text, so each sets a key its own way.
SET_SOURCE = {
    "postgresql": "jsonb_set(payload, '{source}', to_jsonb(CAST(:new AS text)))",
    "sqlite": "json_set(payload, '$.source', :new)",
}
# Both keep a key the payload already has and add the ones it lacks.
ADD_OUTCOME_FIELDS = {
    "postgresql": """CAST('{"agent": null, "refused": false, "agents": []}' AS jsonb) || payload""",
    "sqlite": "json_insert(payload, '$.agent', NULL, '$.refused', json('false'), '$.agents', json('[]'))",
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


def _rename_served_event(old: str, new: str, version: int) -> None:
    """Rename every stored ``old`` row to ``new`` and set its version to ``version``."""
    op.execute(
        sa.text("UPDATE raw_events SET event_type = :new, event_version = :version WHERE event_type = :old").bindparams(
            old=old, new=new, version=version
        )
    )


def upgrade() -> None:
    """Rename stored ``compose.completion_served`` rows to ``compose.turn_served`` version 1.

    A version 1 row has no ``agent``, ``refused`` or ``agents``, which the renamed event requires, so it
    first gets the values a turn without an agent has. The ``completion_request`` attach source becomes
    ``turn_request``. No continuous aggregate reads the renamed event or an attach's source.
    """
    add_outcome_fields = ADD_OUTCOME_FIELDS[op.get_bind().dialect.name]
    op.execute(
        f"UPDATE raw_events SET payload = {add_outcome_fields}"
        " WHERE event_type = 'compose.completion_served' AND event_version = 1"
    )
    _rename_served_event("compose.completion_served", "compose.turn_served", 1)
    _relabel_attach_source("completion_request", "turn_request")


def downgrade() -> None:
    """Rename the rows back to ``compose.completion_served`` and relabel the attach source back.

    Every row comes back as version 2, the version that carries all of its fields.
    """
    _relabel_attach_source("turn_request", "completion_request")
    _rename_served_event("compose.turn_served", "compose.completion_served", 2)
