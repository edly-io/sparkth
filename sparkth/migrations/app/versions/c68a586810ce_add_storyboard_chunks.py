"""add storyboard chunks

Revision ID: c68a586810ce
Revises: c689d8f71632
Create Date: 2027-01-01 12:58:38.527002

"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c68a586810ce"
down_revision: Union[str, Sequence[str], None] = "c689d8f71632"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_column(name: str) -> sa.Column:
    """Create a required column that is JSONB on PostgreSQL and plain JSON elsewhere, empty list by default."""
    return sa.Column(
        name,
        sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
        nullable=False,
        server_default=sa.text("'[]'"),
    )


def upgrade() -> None:
    """Upgrade schema."""
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TYPE storyboardchangesetstatus ADD VALUE IF NOT EXISTS 'building'")
    op.add_column("storyboard_change_sets", _json_column("chunks"))
    op.add_column("storyboard_change_sets", _json_column("shared_parts"))
    # The default only fills the rows that exist; the model gives every new row its own value.
    with op.batch_alter_table("storyboard_change_sets") as batch:
        batch.alter_column("chunks", server_default=None)
        batch.alter_column("shared_parts", server_default=None)
    op.add_column("storyboard_courses", sa.Column("url", sqlmodel.sql.sqltypes.AutoString(length=2048), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("storyboard_courses", "url")
    op.drop_column("storyboard_change_sets", "shared_parts")
    op.drop_column("storyboard_change_sets", "chunks")
    # The 'building' value stays in the PostgreSQL enum, because an enum value cannot be removed.
