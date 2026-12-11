"""Add an indexed parent_scope_path to roles and groups.

Roles and groups sit at the top of the scope tree, so the column stays empty for every row.

Authored with LLM (Claude) assistance.
"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "cee8e7cf4a4d"
down_revision: Union[str, Sequence[str], None] = "46b588f02ab1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the column and its index to the role and user_group tables."""
    op.add_column("role", sa.Column("parent_scope_path", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.create_index(op.f("ix_role_parent_scope_path"), "role", ["parent_scope_path"], unique=False)
    op.add_column("user_group", sa.Column("parent_scope_path", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.create_index(op.f("ix_user_group_parent_scope_path"), "user_group", ["parent_scope_path"], unique=False)


def downgrade() -> None:
    """Drop the index and the column from the user_group and role tables."""
    op.drop_index(op.f("ix_user_group_parent_scope_path"), table_name="user_group")
    op.drop_column("user_group", "parent_scope_path")
    op.drop_index(op.f("ix_role_parent_scope_path"), table_name="role")
    op.drop_column("role", "parent_scope_path")
