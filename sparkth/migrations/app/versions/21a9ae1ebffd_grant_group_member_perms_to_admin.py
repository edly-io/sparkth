"""grant group member perms to admin

Revision ID: 21a9ae1ebffd
Revises: 8c14826347d8
Create Date: 2026-11-26 13:43:23.695015

Grants the group-membership permissions (group.member.add/remove) to the seeded ``admin``
role, so existing admins can manage group members through the API.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "21a9ae1ebffd"
down_revision: Union[str, Sequence[str], None] = "8c14826347d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Literal strings — a migration is a historical snapshot and must not import permission/role
# symbols (a later rename or removal would break replaying history).
_ROLE = "admin"
_PERMISSIONS = ("group.member.add", "group.member.remove")


_role = sa.table("role", sa.column("id"), sa.column("name"))
_role_permission = sa.table(
    "role_permission",
    sa.column("role_id"),
    sa.column("permission"),
    sa.column("created_at"),
    sa.column("updated_at"),
)


def upgrade() -> None:
    for permission in _PERMISSIONS:
        # INSERT ... SELECT so it is a no-op when the admin role hasn't been seeded.
        admin = sa.select(_role.c.id, sa.literal(permission), sa.func.now(), sa.func.now()).where(_role.c.name == _ROLE)
        op.execute(_role_permission.insert().from_select(["role_id", "permission", "created_at", "updated_at"], admin))


def downgrade() -> None:
    admin_ids = sa.select(_role.c.id).where(_role.c.name == _ROLE)
    op.execute(
        _role_permission.delete().where(
            _role_permission.c.permission.in_(_PERMISSIONS), _role_permission.c.role_id.in_(admin_ids)
        )
    )
