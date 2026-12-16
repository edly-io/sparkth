"""add change snapshots to compose messages

Revision ID: 1b73754621cf
Revises: 2fab00f3d6f6
Create Date: 2026-12-16 13:57:13.528957

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1b73754621cf"
down_revision: Union[str, Sequence[str], None] = "2fab00f3d6f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add what the plugin that changed a reply's blocks keeps about those changes."""
    op.add_column("compose_messages", sa.Column("change_snapshots", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    """Drop the records kept about a reply's changes."""
    op.drop_column("compose_messages", "change_snapshots")
