"""seed the pxc_lms account and its role

Revision ID: 90ca4bbd9145
Revises: 05e3a64e5c3a
Create Date: 2026-11-26 23:14:32.721727

Seeds the built-in ``pxc_lms`` account, which stands for the connected LMS, with no password and an address
under ``.invalid``, so it can neither sign in nor receive mail. It also seeds the built-in ``pxc_lms_user``
role holding ``pxc.activity.play`` and ``pxc.activity.edit``, and assigns that role to the account at
``global``. The upgrade fails if an account already goes by the username or a role by the role name.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from uuid6 import uuid7

# revision identifiers, used by Alembic.
revision: str = "90ca4bbd9145"
down_revision: Union[str, Sequence[str], None] = "05e3a64e5c3a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Literal strings: a migration is a historical snapshot and must not import permission/role symbols.
_USERNAME = "pxc_lms"
_EMAIL = "pxc_lms@sparkth.invalid"
_ROLE = "pxc_lms_user"
_PERMISSIONS = ("pxc.activity.play", "pxc.activity.edit")
_GLOBAL = "global"
_ROLE_DESCRIPTION = "Held by the pxc_lms account: lets the connected LMS launch PXC activities"

_user = sa.table(
    "user",
    sa.column("id"),
    sa.column("name"),
    sa.column("username"),
    sa.column("email"),
    sa.column("hashed_password"),
    sa.column("uuid"),
    sa.column("email_verified"),
    sa.column("is_deleted"),
    sa.column("created_at"),
    sa.column("updated_at"),
)
_role = sa.table(
    "role",
    sa.column("id"),
    sa.column("name"),
    sa.column("description"),
    sa.column("is_builtin"),
    sa.column("created_at"),
    sa.column("updated_at"),
)
_role_permission = sa.table(
    "role_permission",
    sa.column("role_id"),
    sa.column("permission"),
    sa.column("created_at"),
    sa.column("updated_at"),
)
_role_assignment = sa.table(
    "role_assignment",
    sa.column("user_id"),
    sa.column("role_id"),
    sa.column("scope"),
    sa.column("scope_object_id"),
    sa.column("is_deleted"),
    sa.column("created_at"),
    sa.column("updated_at"),
)
_group_role_assignment = sa.table("group_role_assignment", sa.column("role_id"))
_group_membership = sa.table("group_membership", sa.column("user_id"))


def upgrade() -> None:
    conn = op.get_bind()
    if conn.execute(sa.select(_user.c.id).where(_user.c.username == _USERNAME)).first():
        raise RuntimeError(f"An account named {_USERNAME!r} already exists; rename it before upgrading.")
    if conn.execute(sa.select(_role.c.id).where(_role.c.name == _ROLE)).first():
        raise RuntimeError(f"A role named {_ROLE!r} already exists; rename it before upgrading.")
    now = sa.func.now()
    user_id = conn.execute(
        _user.insert()
        .values(
            name="PXC LMS",
            username=_USERNAME,
            email=_EMAIL,
            hashed_password=None,
            uuid=uuid7(),
            email_verified=False,
            is_deleted=False,
            created_at=now,
            updated_at=now,
        )
        .returning(_user.c.id)
    ).scalar_one()
    role_id = conn.execute(
        _role.insert()
        .values(name=_ROLE, description=_ROLE_DESCRIPTION, is_builtin=True, created_at=now, updated_at=now)
        .returning(_role.c.id)
    ).scalar_one()
    conn.execute(
        _role_permission.insert().values(
            [
                {"role_id": role_id, "permission": permission, "created_at": now, "updated_at": now}
                for permission in _PERMISSIONS
            ]
        )
    )
    conn.execute(
        _role_assignment.insert().values(
            user_id=user_id,
            role_id=role_id,
            scope=_GLOBAL,
            scope_object_id=None,
            is_deleted=False,
            created_at=now,
            updated_at=now,
        )
    )


def downgrade() -> None:
    role_ids = sa.select(_role.c.id).where(_role.c.name == _ROLE)
    for role_table in (_role_assignment, _group_role_assignment, _role_permission):
        op.execute(role_table.delete().where(role_table.c.role_id.in_(role_ids)))
    op.execute(_role.delete().where(_role.c.name == _ROLE))
    user_ids = sa.select(_user.c.id).where(_user.c.username == _USERNAME)
    for user_table in (_role_assignment, _group_membership):
        op.execute(user_table.delete().where(user_table.c.user_id.in_(user_ids)))
    op.execute(_user.delete().where(_user.c.username == _USERNAME))
