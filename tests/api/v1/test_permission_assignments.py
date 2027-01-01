"""Tests for the API that lists the role assignments of users across roles."""

import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.constants import (
    MAX_ASSIGNMENT_FILTER_VALUES,
    MAX_ASSIGNMENT_PAGE_SIZE,
    MAX_SCOPE_KIND_LENGTH,
)
from sparkth.core.models.user import User
from sparkth.core.permissions.models import Group, Role
from sparkth.core.permissions.role_assignments import assign_default_roles
from sparkth.lib.testing import (
    add_role_assignment,
    assign_through_group,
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


async def test_lists_a_users_assignments_of_a_role_the_caller_may_read(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    grader = await make_role(session, "grader", [])
    await allow_reading_role(session, current_user, grader)
    sara = await make_user(session, "sara")
    given_to_sara = await add_role_assignment(session, sara, grader, "global", None)
    membership, given_to_group = await assign_through_group(session, sara, grader, "plugin", "pxc")
    group = await session.get(Group, membership.group_id)
    assert group is not None
    await session.commit()

    response = await client.get(ASSIGNMENTS_URL)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert [(assignment["source"], assignment["id"]) for assignment in body["assignments"]] == [
        ("user", given_to_sara.id),
        ("group", given_to_group.id),
    ]
    given_directly, through_group = body["assignments"]
    assert given_directly.pop("assigned_at")
    assert given_directly == {
        "id": given_to_sara.id,
        "assignee_id": sara.id,
        "assignee_name": sara.name,
        "assignee_username": "sara",
        "role_id": grader.id,
        "role_name": "grader",
        "scope": "global",
        "scope_object_id": None,
        "source": "user",
    }
    assert through_group.pop("assigned_at")
    assert through_group == {
        "id": given_to_group.id,
        "assignee_id": sara.id,
        "assignee_name": sara.name,
        "assignee_username": "sara",
        "role_id": grader.id,
        "role_name": "grader",
        "scope": "plugin",
        "scope_object_id": "pxc",
        "source": "group",
        "group_id": group.id,
        "group_name": group.name,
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


async def test_returns_one_page_of_users_with_the_total_of_users(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    grader = await make_role(session, "grader", [])
    await allow_reading_role(session, current_user, grader)
    for username in ("first", "second", "third"):
        user = await make_user(session, username)
        await add_role_assignment(session, user, grader, "global", None)
        await add_role_assignment(session, user, grader, "plugin", "pxc")
    await session.commit()

    body = (await client.get(ASSIGNMENTS_URL, params={"limit": 2, "offset": 2})).json()

    assert body["total"] == 3
    assert len(body["assignments"]) == 2
    assert len({assignment["assignee_id"] for assignment in body["assignments"]}) == 1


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


async def test_keeps_the_assignments_of_any_of_the_roles_asked_for(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_permissions(session, current_user, ["role.read"], "global", None)
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    sara = await make_user(session, "sara")
    for role in (grader, editor, await make_role(session, "viewer", [])):
        await add_role_assignment(session, sara, role, "global", None)
    await session.commit()

    body = (await client.get(ASSIGNMENTS_URL, params={"role_id": [grader.id, editor.id]})).json()

    assert {assignment["role_name"] for assignment in body["assignments"]} == {"grader", "editor"}


async def test_lists_only_the_readable_roles_among_those_asked_for(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    await allow_reading_role(session, current_user, grader)
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, grader, "global", None)
    await add_role_assignment(session, sara, editor, "global", None)
    await session.commit()

    body = (await client.get(ASSIGNMENTS_URL, params={"role_id": [grader.id, editor.id]})).json()

    assert [assignment["role_name"] for assignment in body["assignments"]] == ["grader"]


async def test_keeps_the_assignments_at_any_of_the_scopes_asked_for(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_permissions(session, current_user, ["role.read"], "global", None)
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, grader, "global", None)
    await add_role_assignment(session, sara, grader, "plugin", "pxc")
    await add_role_assignment(session, sara, grader, "user", str(sara.id))
    await session.commit()

    body = (await client.get(ASSIGNMENTS_URL, params={"scope": ["plugin", "user"], "role_id": grader.id})).json()

    assert {assignment["scope"] for assignment in body["assignments"]} == {"plugin", "user"}


@pytest.mark.parametrize(
    ("filter_name", "too_many"),
    [
        ("role_id", list(range(1, MAX_ASSIGNMENT_FILTER_VALUES + 2))),
        ("scope", ["plugin"] * (MAX_ASSIGNMENT_FILTER_VALUES + 1)),
    ],
)
async def test_rejects_more_filter_values_than_the_limit(
    client: AsyncClient, session: AsyncSession, current_user: User, filter_name: str, too_many: list[int] | list[str]
) -> None:
    await grant_permissions(session, current_user, ["role.read"], "global", None)

    response = await client.get(ASSIGNMENTS_URL, params={filter_name: too_many})

    assert response.status_code == 422


async def test_rejects_a_scope_longer_than_a_scope_kind_can_be(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_permissions(session, current_user, ["role.read"], "global", None)

    response = await client.get(ASSIGNMENTS_URL, params={"scope": "x" * (MAX_SCOPE_KIND_LENGTH + 1)})

    assert response.status_code == 422


async def test_rejects_a_search_of_only_spaces(client: AsyncClient, session: AsyncSession, current_user: User) -> None:
    await grant_permissions(session, current_user, ["role.read"], "global", None)

    response = await client.get(ASSIGNMENTS_URL, params={"search": "   "})

    assert response.status_code == 422


async def test_keeps_only_the_assignments_matching_the_scope_and_the_search(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    grader = await make_role(session, "grader", [])
    await allow_reading_role(session, current_user, grader)
    for name, scope, scope_object_id in (
        ("cs-lead", "plugin", "pxc"),
        ("cs-intern", "global", None),
        ("maths-lead", "plugin", "pxc"),
    ):
        user = await make_user(session, name)
        user.name = name
        await add_role_assignment(session, user, grader, scope, scope_object_id)
    await session.commit()

    body = (await client.get(ASSIGNMENTS_URL, params={"scope": "plugin", "search": "lead cs"})).json()

    assert body["total"] == 1
    assert [assignment["assignee_name"] for assignment in body["assignments"]] == ["cs-lead"]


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
