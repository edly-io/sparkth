from typing import cast

import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.lib.permissions import ANALYTICS_READ, can
from sparkth.lib.permissions.scopes import GROUP, ROLE, WHITELIST
from sparkth.lib.testing import AuditEventsFetcher, grant_global_permission, grant_permission_at_scope
from tests.permissions.nested_scopes import COURSE, ORG, NestedCourse, register_nested_scopes

URL = "/api/v1/permissions/can"
BATCH_URL = f"{URL}/batch"


@pytest.fixture
async def role_grant(session: AsyncSession, current_user: User) -> None:
    """Give the current user ``analytics.read`` at ``role:5`` only."""
    await grant_permission_at_scope(session, cast(int, current_user.id), "analytics.read", ROLE, "5")
    await session.commit()


@pytest.fixture
async def nested_course(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """Register the nested scopes and store course 42 under ``nested_org:5``."""
    register_nested_scopes(monkeypatch)
    session.add(NestedCourse(id=42, parent_scope_path="nested_org:5"))
    await session.commit()


async def _get_answers(client: AsyncClient, *checks: dict[str, str]) -> list[bool]:
    """Ask the batch route the checks and return its answers, in order."""
    resp = await client.post(BATCH_URL, json=list(checks))
    assert resp.status_code == 200
    return [item["allowed"] for item in resp.json()]


async def test_check_is_false_without_permission(client: AsyncClient, current_user: User) -> None:
    assert await _get_answers(client, {"permission": "analytics.read", "scope": "global"}) == [False]


async def test_check_without_an_object_id_is_true_for_a_global_grant(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_global_permission(session, cast(int, current_user.id), "analytics.read")
    await session.commit()

    assert await _get_answers(client, {"permission": "analytics.read", "scope": ROLE.name}) == [True]


async def test_check_without_an_object_id_is_false_when_held_at_no_object(
    client: AsyncClient, current_user: User
) -> None:
    assert await _get_answers(client, {"permission": "analytics.read", "scope": ROLE.name}) == [False]


@pytest.mark.usefixtures("role_grant")
async def test_check_without_an_object_id_ignores_grants_at_other_scopes(client: AsyncClient) -> None:
    assert await _get_answers(client, {"permission": "analytics.read", "scope": GROUP.name}) == [False]


async def test_check_at_an_objectless_scope_is_true_for_a_global_grant(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_global_permission(session, cast(int, current_user.id), "email.whitelist.read")
    await session.commit()

    assert await _get_answers(client, {"permission": "email.whitelist.read", "scope": WHITELIST.name}) == [True]


@pytest.mark.usefixtures("role_grant")
async def test_batch_resolves_the_permission_before_the_scope(client: AsyncClient) -> None:
    resp = await client.post(BATCH_URL, json=[{"permission": "does.not.exist", "scope": "nope"}])
    assert resp.status_code == 422
    assert "does.not.exist" in str(resp.json()["detail"])


@pytest.mark.usefixtures("role_grant")
async def test_batch_answers_in_request_order_and_echoes_each_check(client: AsyncClient) -> None:
    resp = await client.post(
        BATCH_URL,
        json=[
            {"permission": "analytics.read", "scope": ROLE.name, "scope_object_id": "5"},
            {"permission": "analytics.read", "scope": ROLE.name, "scope_object_id": "6"},
            {"permission": "analytics.read", "scope": ROLE.name},
            {"permission": "analytics.read", "scope": "global"},
        ],
    )

    assert resp.status_code == 200
    assert resp.json() == [
        {"permission": "analytics.read", "scope": "role", "scope_object_id": "5", "allowed": True},
        {"permission": "analytics.read", "scope": "role", "scope_object_id": "6", "allowed": False},
        {"permission": "analytics.read", "scope": "role", "scope_object_id": None, "allowed": True},
        {"permission": "analytics.read", "scope": "global", "scope_object_id": None, "allowed": False},
    ]


async def test_batch_unknown_permission_fails_the_whole_request(client: AsyncClient, current_user: User) -> None:
    resp = await client.post(
        BATCH_URL,
        json=[{"permission": "analytics.read", "scope": "global"}, {"permission": "does.not.exist", "scope": "global"}],
    )
    assert resp.status_code == 422
    assert "does.not.exist" in str(resp.json()["detail"])


async def test_batch_unknown_scope_returns_422(client: AsyncClient, current_user: User) -> None:
    resp = await client.post(BATCH_URL, json=[{"permission": "analytics.read", "scope": "nope"}])
    assert resp.status_code == 422


async def test_batch_object_id_with_a_slash_returns_422(client: AsyncClient, current_user: User) -> None:
    check = {"permission": "analytics.read", "scope": ROLE.name, "scope_object_id": "5/x"}
    resp = await client.post(BATCH_URL, json=[check])
    assert resp.status_code == 422


async def test_batch_accepts_50_checks_and_rejects_51(client: AsyncClient, current_user: User) -> None:
    check = {"permission": "analytics.read", "scope": "global"}

    accepted = await client.post(BATCH_URL, json=[check] * 50)
    assert accepted.status_code == 200
    assert len(accepted.json()) == 50
    assert (await client.post(BATCH_URL, json=[check] * 51)).status_code == 422


async def test_batch_with_no_checks_returns_an_empty_list(client: AsyncClient, current_user: User) -> None:
    resp = await client.post(BATCH_URL, json=[])
    assert resp.status_code == 200
    assert resp.json() == []


async def test_batch_check_without_a_scope_fails_the_whole_request(client: AsyncClient, current_user: User) -> None:
    checks = [{"permission": "analytics.read", "scope": "global"}, {"permission": "analytics.read"}]
    resp = await client.post(BATCH_URL, json=checks)
    assert resp.status_code == 422


async def test_batch_requires_authentication(client: AsyncClient) -> None:
    resp = await client.post(BATCH_URL, json=[{"permission": "analytics.read", "scope": "global"}])
    assert resp.status_code == 401


async def test_batch_records_no_audit_event(
    client: AsyncClient, current_user: User, audit_events: AuditEventsFetcher
) -> None:
    assert await _get_answers(client, {"permission": "analytics.read", "scope": "global"}) == [False]

    assert await audit_events() == []


async def test_single_check_probe_is_not_served(client: AsyncClient, current_user: User) -> None:
    check = {"permission": "analytics.read", "scope": "global"}

    assert (await client.get(URL, params=check)).status_code == 404
    assert (await client.post(URL, json=check)).status_code == 404


COURSE_CHECK = {"permission": "analytics.read", "scope": COURSE.name, "scope_object_id": "42"}


@pytest.mark.usefixtures("nested_course")
async def test_check_at_a_nested_object_honours_a_role_assignment_at_its_ancestor(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_permission_at_scope(session, cast(int, current_user.id), "analytics.read", ORG, "5")

    assert await _get_answers(client, COURSE_CHECK) == [True]
    assert await can(current_user, ANALYTICS_READ, COURSE, "nested_org:5/nested_course:42", session)


@pytest.mark.usefixtures("nested_course")
async def test_check_at_a_nested_object_is_false_without_a_role_assignment_on_its_path(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_permission_at_scope(session, cast(int, current_user.id), "analytics.read", ORG, "6")

    assert await _get_answers(client, COURSE_CHECK) == [False]


@pytest.mark.usefixtures("nested_course")
async def test_check_at_an_id_that_names_no_record_is_answered(client: AsyncClient, current_user: User) -> None:
    checks = [{**COURSE_CHECK, "scope_object_id": object_id} for object_id in ("999", "abc")]

    assert await _get_answers(client, *checks) == [False, False]


@pytest.mark.usefixtures("nested_course")
async def test_check_at_an_id_that_names_no_record_honours_a_role_assignment_at_that_id(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_permission_at_scope(session, cast(int, current_user.id), "analytics.read", COURSE, "999")

    assert await _get_answers(client, {**COURSE_CHECK, "scope_object_id": "999"}) == [True]


@pytest.mark.usefixtures("nested_course")
async def test_check_at_a_record_with_a_corrupt_stored_path_fails_the_request(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    session.add(NestedCourse(id=50, parent_scope_path="unknown_scope:1"))
    await session.commit()

    with pytest.raises(ValueError):
        await client.post(BATCH_URL, json=[{**COURSE_CHECK, "scope_object_id": "50"}])


@pytest.mark.usefixtures("nested_course")
async def test_batch_keeps_answers_in_request_order_across_scopes(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    user_id = cast(int, current_user.id)
    await grant_permission_at_scope(session, user_id, "analytics.read", ORG, "5")
    await grant_permission_at_scope(session, user_id, "audit.read", ROLE, "7")
    role_check = {"permission": "audit.read", "scope": ROLE.name}
    checks = [
        COURSE_CHECK,
        {**role_check, "scope_object_id": "8"},
        role_check,
        {**role_check, "scope_object_id": "7"},
        {**COURSE_CHECK, "scope_object_id": "999"},
    ]

    assert await _get_answers(client, *checks) == [True, False, True, True, False]


@pytest.mark.usefixtures("nested_course")
async def test_check_without_an_object_id_is_true_for_a_role_assignment_at_an_ancestor_object(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await grant_permission_at_scope(session, cast(int, current_user.id), "analytics.read", ORG, "5")
    await session.commit()

    assert await _get_answers(client, {"permission": "analytics.read", "scope": COURSE.name}) == [True]
