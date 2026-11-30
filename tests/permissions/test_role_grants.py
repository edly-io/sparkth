"""Tests for listing the active role grants of users and groups across roles."""

from datetime import datetime, timedelta, timezone

from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.enums import AssigneeType
from sparkth.core.permissions.grants import get_role_grants
from sparkth.core.permissions.models import Group, GroupRoleAssignment, Role
from sparkth.core.permissions.types import RoleGrant
from sparkth.lib.testing import add_role_assignment, make_role, make_user

FIRST_DAY = datetime(2026, 1, 1, tzinfo=timezone.utc)


async def add_group_role_assignment(
    session: AsyncSession, group_name: str, role: Role, scope: str, scope_object_id: str | None
) -> GroupRoleAssignment:
    """Create a group and assign a role to it.

    Args:
        session: The database session to write with.
        group_name: The new group's name.
        role: The role to assign.
        scope: The scope kind to assign it at.
        scope_object_id: The object within that scope, or ``None`` for an objectless scope.

    Returns:
        The group's new role assignment.
    """
    group = Group(name=group_name)
    session.add(group)
    await session.flush()
    assert group.id is not None and role.id is not None
    assignment = GroupRoleAssignment(group_id=group.id, role_id=role.id, scope=scope, scope_object_id=scope_object_id)
    session.add(assignment)
    await session.flush()
    return assignment


async def test_lists_user_and_group_grants_newest_first(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    user_assignment = await add_role_assignment(session, sara, grader, "global", None)
    user_assignment.created_at = FIRST_DAY
    group_assignment = await add_group_role_assignment(session, "cs-staff", grader, "plugin", "openedx")
    group_assignment.created_at = FIRST_DAY + timedelta(days=1)
    await session.flush()
    await session.refresh(user_assignment)
    await session.refresh(group_assignment)

    grants = await get_role_grants(None, session, limit=10, offset=0)

    assert group_assignment.id is not None and user_assignment.id is not None
    assert sara.id is not None and grader.id is not None
    assert grants == [
        RoleGrant(
            id=group_assignment.id,
            assignee_type=AssigneeType.GROUP,
            assignee_id=group_assignment.group_id,
            assignee_name="cs-staff",
            role_id=grader.id,
            role_name="grader",
            scope="plugin",
            scope_object_id="openedx",
            assigned_at=group_assignment.created_at,
        ),
        RoleGrant(
            id=user_assignment.id,
            assignee_type=AssigneeType.USER,
            assignee_id=sara.id,
            assignee_name=sara.name,
            role_id=grader.id,
            role_name="grader",
            scope="global",
            scope_object_id=None,
            assigned_at=user_assignment.created_at,
        ),
    ]


async def test_keeps_only_the_grants_of_the_roles_asked_for(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, grader, "global", None)
    await add_role_assignment(session, sara, editor, "global", None)
    await add_group_role_assignment(session, "cs-staff", editor, "global", None)
    assert grader.id is not None

    grants = await get_role_grants({grader.id}, session, limit=10, offset=0)

    assert [(grant.assignee_type, grant.role_name) for grant in grants] == [(AssigneeType.USER, "grader")]


async def test_leaves_out_revoked_grants_and_grants_to_deleted_users(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    revoked = await add_role_assignment(session, sara, grader, "global", None)
    revoked.is_deleted = True
    deleted_user = await make_user(session, "gone")
    await add_role_assignment(session, deleted_user, grader, "global", None)
    deleted_user.is_deleted = True
    revoked_from_group = await add_group_role_assignment(session, "cs-staff", grader, "global", None)
    revoked_from_group.is_deleted = True
    await session.flush()

    assert await get_role_grants(None, session, limit=10, offset=0) == []


async def test_returns_one_page(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    assignments = []
    for day, username in enumerate(["first", "second", "third"]):
        assignment = await add_role_assignment(session, await make_user(session, username), grader, "global", None)
        assignment.created_at = FIRST_DAY + timedelta(days=day)
        assignments.append(assignment)
    await session.flush()

    grants = await get_role_grants(None, session, limit=1, offset=1)

    assert [grant.id for grant in grants] == [assignments[1].id]


async def test_orders_grants_given_at_the_same_time_by_assignee_type_then_newest_id(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    first_user = await add_role_assignment(session, await make_user(session, "first"), grader, "global", None)
    second_user = await add_role_assignment(session, await make_user(session, "second"), grader, "global", None)
    group = await add_group_role_assignment(session, "cs-staff", grader, "global", None)
    for assignment in (first_user, second_user, group):
        assignment.created_at = FIRST_DAY
    await session.flush()

    grants = await get_role_grants(None, session, limit=10, offset=0)

    assert [(grant.assignee_type, grant.id) for grant in grants] == [
        (AssigneeType.GROUP, group.id),
        (AssigneeType.USER, second_user.id),
        (AssigneeType.USER, first_user.id),
    ]
