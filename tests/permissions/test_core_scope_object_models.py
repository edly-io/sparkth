"""Tests for the core table models that are objects of a permission scope.

Authored with LLM (Claude) assistance.
"""

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.models import Group, Role
from sparkth.lib.permissions import get_accessible_scope_object_filter
from sparkth.lib.permissions.scopes import GROUP, ROLE, PermissionScopeObject
from sparkth.lib.testing import make_role


def test_a_role_has_a_one_segment_scope_path() -> None:
    assert Role(id=3, name="reader").path == "role:3"


def test_a_group_has_a_one_segment_scope_path() -> None:
    assert Group(id=7, name="staff").path == "group:7"


async def test_the_role_filter_matches_the_roles_a_role_assignment_names(session: AsyncSession) -> None:
    reader = await make_role(session, "reader", [])
    await make_role(session, "writer", [])
    role_assignments = {PermissionScopeObject(ROLE, str(reader.id))}

    rows = await session.exec(select(Role.name).where(get_accessible_scope_object_filter(Role, role_assignments)))

    assert rows.all() == ["reader"]


async def test_the_group_filter_matches_the_groups_a_role_assignment_names(session: AsyncSession) -> None:
    staff = Group(name="staff")
    session.add(staff)
    session.add(Group(name="guests"))
    await session.flush()
    role_assignments = {PermissionScopeObject(GROUP, str(staff.id))}

    rows = await session.exec(select(Group.name).where(get_accessible_scope_object_filter(Group, role_assignments)))

    assert rows.all() == ["staff"]
