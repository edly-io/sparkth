"""add storyboard change sets and courses

Revision ID: c689d8f71632
Revises: decd6af84242
Create Date: 2026-12-31 10:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c689d8f71632"
down_revision: Union[str, Sequence[str], None] = "decd6af84242"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CHANGE_SET_KIND = sa.Enum("create", "update", name="storyboardchangesetkind")
CHANGE_SET_STATUS = sa.Enum(
    "proposed", "applied", "partly_applied", "stale", "cancelled", name="storyboardchangesetstatus"
)


def _json_column(name: str) -> sa.Column:
    """Create a required column that is JSONB on PostgreSQL and plain JSON elsewhere."""
    return sa.Column(name, sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=False)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "storyboard_courses",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("publishing_plugin", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=False),
        sa.Column("course_key", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=False),
        _json_column("document_ids"),
        _json_column("applied_outline"),
        _json_column("revisions"),
        _json_column("node_map"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "publishing_plugin", "course_key"),
    )
    op.create_index(op.f("ix_storyboard_courses_user_id"), "storyboard_courses", ["user_id"], unique=False)
    op.create_table(
        "storyboard_change_sets",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("kind", CHANGE_SET_KIND, nullable=False),
        sa.Column("status", CHANGE_SET_STATUS, nullable=False),
        _json_column("outline"),
        _json_column("changes"),
        _json_column("decisions"),
        _json_column("flags"),
        _json_column("element_texts"),
        _json_column("revisions"),
        sa.Column("storyboard_course_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["storyboard_course_id"],
            ["storyboard_courses.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_storyboard_change_sets_user_id"), "storyboard_change_sets", ["user_id"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_storyboard_change_sets_user_id"), table_name="storyboard_change_sets")
    op.drop_table("storyboard_change_sets")
    op.drop_index(op.f("ix_storyboard_courses_user_id"), table_name="storyboard_courses")
    op.drop_table("storyboard_courses")
    CHANGE_SET_STATUS.drop(op.get_bind(), checkfirst=True)
    CHANGE_SET_KIND.drop(op.get_bind(), checkfirst=True)
