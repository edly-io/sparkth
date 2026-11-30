"""Tests for the API that lists role assignments across roles."""

from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.constants import MAX_ASSIGNMENT_PAGE_SIZE
from sparkth.core.models.user import User
from sparkth.core.permissions.grants import assign_default_roles
from sparkth.core.permissions.models import Role
from sparkth.lib.testing import (
    add_group_role_assignment,
    add_role_assignment,
    grant_permissions,
    make_role,
    make_user,
)

ASSIGNMENTS_URL = "/api/v1/permissions/assignments"


async def allow_reading_role(session: AsyncSession, user: User, role: Role) -> None:
    """Let a user read one role only.

    Args:
        session: The database session to write with.
        user: The user to give ``role.read`` to.
        role: The role the permission is given at.
    """
    await grant_permissions(session, user, ["role.read"], "role", str(role.id))


async def test_lists_the_assignments_of_a_role_the_caller_may_read(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    grader = await make_role(session, "grader", [])
    await allow_reading_role(session, current_user, grader)
    sara = await make_user(session, "sara")
    user_assignment = await add_role_assignment(session, sara, grader, "global", None)
    group_assignment = await add_group_role_assignment(session, "cs-staff", grader, "plugin", "pxc")
    await session.commit()

    response = await client.get(ASSIGNMENTS_URL)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert {(assignment["assignee_type"], assignment["id"]) for assignment in body["assignments"]} == {
        ("user", user_assignment.id),
        ("group", group_assignment.id),
    }
    group_row = next(assignment for assignment in body["assignments"] if assignment["assignee_type"] == "group")
    assert group_row.pop("assigned_at")
    assert group_row == {
        "id": group_assignment.id,
        "assignee_type": "group",
        "assignee_id": group_assignment.group_id,
        "assignee_name": "cs-staff",
        "role_id": grader.id,
        "role_name": "grader",
        "scope": "plugin",
        "scope_object_id": "pxc",
        "source": "user",
    }


async def test_leaves_out_the_assignments_of_roles_the_caller_may_not_read(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    await allow_reading_role(session, current_user, grader)
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, grader, "global", None)
    await add_role_assignment(session, sara, editor, "global", None)
    await session.commit()

    body = (await client.get(ASSIGNMENTS_URL)).json()

    assert body["total"] == 1
    assert [assignment["role_name"] for assignment in body["assignments"]] == ["grader"]


async def test_lists_every_role_for_a_caller_who_may_read_roles_globally(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_permissions(session, current_user, ["role.read"], "global", None)
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, await make_role(session, "grader", []), "global", None)
    await add_role_assignment(session, sara, await make_role(session, "editor", []), "global", None)
    await session.commit()

    body = (await client.get(ASSIGNMENTS_URL)).json()

    assert {"grader", "editor"} <= {assignment["role_name"] for assignment in body["assignments"]}


async def test_returns_one_page_with_the_total_of_all_pages(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    grader = await make_role(session, "grader", [])
    await allow_reading_role(session, current_user, grader)
    for username in ("first", "second", "third"):
        await add_role_assignment(session, await make_user(session, username), grader, "global", None)
    await session.commit()

    body = (await client.get(ASSIGNMENTS_URL, params={"limit": 2, "offset": 2})).json()

    assert body["total"] == 3
    assert len(body["assignments"]) == 1


async def test_refuses_a_caller_who_may_read_no_role(client: AsyncClient, current_user: User) -> None:
    response = await client.get(ASSIGNMENTS_URL)

    assert response.status_code == 403


async def test_rejects_a_page_larger_than_the_limit(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_permissions(session, current_user, ["role.read"], "global", None)

    response = await client.get(ASSIGNMENTS_URL, params={"limit": MAX_ASSIGNMENT_PAGE_SIZE + 1})

    assert response.status_code == 422


async def test_keeps_only_the_assignments_of_the_role_asked_for(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_permissions(session, current_user, ["role.read"], "global", None)
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, grader, "global", None)
    await add_role_assignment(session, sara, await make_role(session, "editor", []), "global", None)
    await session.commit()

    body = (await client.get(ASSIGNMENTS_URL, params={"role_id": grader.id})).json()

    assert body["total"] == 1
    assert [assignment["role_name"] for assignment in body["assignments"]] == ["grader"]


async def test_lists_nothing_for_a_role_the_caller_may_not_read(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    await allow_reading_role(session, current_user, grader)
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, grader, "global", None)
    await add_role_assignment(session, sara, editor, "global", None)
    await session.commit()

    unreadable = (await client.get(ASSIGNMENTS_URL, params={"role_id": editor.id})).json()
    readable = (await client.get(ASSIGNMENTS_URL, params={"role_id": grader.id})).json()

    assert unreadable == {"assignments": [], "total": 0}
    assert readable["total"] == 1


async def test_keeps_only_the_assignments_matching_the_scope_and_the_search(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    grader = await make_role(session, "grader", [])
    await allow_reading_role(session, current_user, grader)
    await add_group_role_assignment(session, "cs-staff", grader, "plugin", "pxc")
    await add_group_role_assignment(session, "cs-interns", grader, "global", None)
    await add_group_role_assignment(session, "maths-staff", grader, "plugin", "pxc")
    await session.commit()

    body = (await client.get(ASSIGNMENTS_URL, params={"scope": "plugin", "search": "cs"})).json()

    assert body["total"] == 1
    assert [assignment["assignee_name"] for assignment in body["assignments"]] == ["cs-staff"]


async def test_rejects_a_role_id_below_one(client: AsyncClient, session: AsyncSession, current_user: User) -> None:
    await grant_permissions(session, current_user, ["role.read"], "global", None)

    response = await client.get(ASSIGNMENTS_URL, params={"role_id": 0})

    assert response.status_code == 422


async def test_lists_the_roles_given_at_sign_up_after_the_others(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_permissions(session, current_user, ["role.read"], "global", None)
    sara = await make_user(session, "sara")
    omar = await make_user(session, "omar")
    assert omar.id is not None
    await add_role_assignment(session, sara, await make_role(session, "grader", []), "global", None)
    await assign_default_roles(omar.id, session)
    await session.commit()

    body = (await client.get(ASSIGNMENTS_URL)).json()

    sources = [assignment["source"] for assignment in body["assignments"]]
    assert sources[-2:] == ["system", "system"]
    assert "user" in sources[:-2]
