"""add target label to audit events

Revision ID: 7d6ba2d46ce2
Revises: 46b588f02ab1
Create Date: 2026-12-14 18:24:28.023027

"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7d6ba2d46ce2"
down_revision: Union[str, Sequence[str], None] = "46b588f02ab1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the ``target_label`` column to ``audit_events``."""
    op.add_column(
        "audit_events", sa.Column("target_label", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=True)
    )


def downgrade() -> None:
    """Drop the ``target_label`` column from ``audit_events``."""
    op.drop_column("audit_events", "target_label")
