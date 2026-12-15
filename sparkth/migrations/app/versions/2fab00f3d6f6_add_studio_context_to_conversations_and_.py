"""add studio context to conversations and change set to messages

Revision ID: 2fab00f3d6f6
Revises: f8f448867af1
Create Date: 2026-12-15 15:05:54.736942

"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2fab00f3d6f6"
down_revision: Union[str, Sequence[str], None] = "f8f448867af1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add where in Open edX Studio a conversation is held, and the course blocks a message's turn changed."""
    op.add_column(
        "compose_conversations", sa.Column("studio_site_id", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=True)
    )
    op.add_column(
        "compose_conversations",
        sa.Column("studio_course_key", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=True),
    )
    op.add_column("compose_conversations", sa.Column("studio_context", sa.JSON(none_as_null=True), nullable=True))
    op.create_index(
        "idx_compose_conversations_studio_course",
        "compose_conversations",
        ["studio_site_id", "studio_course_key"],
        unique=False,
    )
    op.add_column("compose_messages", sa.Column("change_set", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    """Drop the Studio columns and index of conversations, and the change set of messages."""
    op.drop_column("compose_messages", "change_set")
    op.drop_index("idx_compose_conversations_studio_course", table_name="compose_conversations")
    op.drop_column("compose_conversations", "studio_context")
    op.drop_column("compose_conversations", "studio_course_key")
    op.drop_column("compose_conversations", "studio_site_id")
