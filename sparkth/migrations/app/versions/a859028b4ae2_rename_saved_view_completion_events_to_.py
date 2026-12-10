"""rename saved view completion events to turn

Revision ID: a859028b4ae2
Revises: 90ca4bbd9145
Create Date: 2026-12-08 15:22:17.012865

"""

from typing import Any, Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a859028b4ae2"
down_revision: Union[str, Sequence[str], None] = "90ca4bbd9145"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COMPLETION_SERVED = "compose.completion_served"
TURN_SERVED = "compose.turn_served"
DOCUMENT_ATTACHED = "compose.document_attached"


def _get_renamed_config(
    config: dict[str, Any], old_event: str, new_event: str, old_source: str, new_source: str
) -> dict[str, Any]:
    """Return a saved view's config with the served event and the attach source renamed.

    Args:
        config: The saved view's config.
        old_event: The served event's name to replace.
        new_event: The served event's name to write.
        old_source: The attach source to replace in a ``source`` filter.
        new_source: The attach source to write.

    Returns:
        The config to store, which is ``config`` itself when nothing in it is renamed.
    """
    if config.get("event") == old_event:
        return {**config, "event": new_event}
    if config.get("event") != DOCUMENT_ATTACHED or not config.get("filters"):
        return config
    filters = [
        {**view_filter, "value": new_source}
        if view_filter.get("field") == "source" and view_filter.get("value") == old_source
        else view_filter
        for view_filter in config["filters"]
    ]
    return {**config, "filters": filters}


def _rename(old_event: str, new_event: str, old_source: str, new_source: str) -> None:
    """Rewrite every saved Explore view that names ``old_event`` or filters an attach on ``old_source``."""
    views = sa.table("analytics_view", sa.column("id", sa.Uuid), sa.column("config", sa.JSON))
    conn = op.get_bind()
    for view_id, config in conn.execute(sa.select(views.c.id, views.c.config)).all():
        renamed = _get_renamed_config(config, old_event, new_event, old_source, new_source)
        if renamed != config:
            conn.execute(sa.update(views).where(views.c.id == view_id).values(config=renamed))


def upgrade() -> None:
    """Point saved views at ``compose.turn_served`` and at the ``turn_request`` attach source."""
    _rename(COMPLETION_SERVED, TURN_SERVED, "completion_request", "turn_request")


def downgrade() -> None:
    """Point saved views back at ``compose.completion_served`` and the ``completion_request`` attach source."""
    _rename(TURN_SERVED, COMPLETION_SERVED, "turn_request", "completion_request")
