from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from unittest.mock import patch

import pytest
import typer
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.cli import roles
from sparkth.core.models.user import User
from sparkth.core.permissions.models import Role, RoleAssignment
from sparkth.lib.permissions import PLUGIN_USE, PLUGIN_USER_ROLE, can
from sparkth.lib.permissions.scopes import GLOBAL, PLUGIN, PermissionScopeObject
from sparkth.lib.settings import get_settings
from sparkth.lib.testing import AuditEventsFetcher, FakeRedis, add_role_assignment, make_role


@pytest.fixture
async def cli_session(session: AsyncSession) -> AsyncGenerator[AsyncSession, None]:
    session.sync_session.expire_on_commit = False

    @asynccontextmanager
    async def scope(expire_on_commit: bool = False) -> AsyncGenerator[AsyncSession, None]:
        yield session

    with patch("sparkth.cli.roles.session_scope", scope):
        yield session


async def _seed_user_and_role(session: AsyncSession) -> None:
    session.add(User(name="A", username="alice", email="alice@e.com", hashed_password="x"))
    session.add(Role(name="admin"))
    await session.flush()


async def test_assign_role_creates_assignment(cli_session: AsyncSession) -> None:
    await _seed_user_and_role(cli_session)

    await roles._assign_role("alice", "admin", "global", None)

    assignment = (await cli_session.exec(select(RoleAssignment))).one()
    assert assignment.scope == "global"


async def test_assign_role_names_the_scope_object_in_its_message(
    cli_session: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    await _seed_user_and_role(cli_session)

    await roles._assign_role("alice", "admin", "plugin", "slack")
    await roles._assign_role("alice", "admin", "global", None)

    out = capsys.readouterr().out
    assert "Assigned role 'admin' to alice (scope: plugin:slack)." in out
    assert "Assigned role 'admin' to alice (scope: global)." in out


async def test_assign_role_unknown_user_exits(cli_session: AsyncSession) -> None:
    cli_session.add(Role(name="admin"))
    await cli_session.flush()
    with pytest.raises(typer.Exit):
        await roles._assign_role("ghost", "admin", "global", None)


async def test_assign_role_unknown_role_exits(cli_session: AsyncSession) -> None:
    cli_session.add(User(name="A", username="alice", email="alice@e.com", hashed_password="x"))
    await cli_session.flush()
    with pytest.raises(typer.Exit):
        await roles._assign_role("alice", "nope", "global", None)


async def test_assign_role_non_global_scope_without_id_exits(cli_session: AsyncSession) -> None:
    await _seed_user_and_role(cli_session)
    # "course" is not a registered scope kind app-wide, so this now exits via get_permission_scope
    # raising PermissionScopeNotFound — the pairing check never runs. The dangling
    # (scope="course", scope_object_id=NULL) row must still not be created.
    with pytest.raises(typer.Exit):
        await roles._assign_role("alice", "admin", "course", None)
    assert (await cli_session.exec(select(RoleAssignment))).all() == []


async def test_assign_role_global_scope_with_id_exits(cli_session: AsyncSession) -> None:
    await _seed_user_and_role(cli_session)
    # "global" is objectless; passing an id is a contradiction now caught via the engine's
    # InvalidScopeObjectId, not a hardcoded CLI pairing check. The contradictory
    # (scope="global", scope_object_id="42") row must not be created.
    with pytest.raises(typer.Exit):
        await roles._assign_role("alice", "admin", "global", "42")
    assert (await cli_session.exec(select(RoleAssignment))).all() == []


async def test_assign_role_unknown_scope_exits(cli_session: AsyncSession) -> None:
    await _seed_user_and_role(cli_session)
    # "corse" is not a registered scope kind (typo for "course"); it must be rejected
    # rather than silently persisting a no-op assignment.
    with pytest.raises(typer.Exit):
        await roles._assign_role("alice", "admin", "corse", "42")
    assert (await cli_session.exec(select(RoleAssignment))).all() == []


async def test_assign_role_where_a_permission_cannot_be_granted_exits_and_says_why(
    cli_session: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    cli_session.add(User(name="A", username="alice", email="alice@e.com", hashed_password="x"))
    await make_role(cli_session, "user-reader", ["user.read"])

    with pytest.raises(typer.Exit) as excinfo:
        await roles._assign_role("alice", "user-reader", "whitelist", None)

    assert excinfo.value.exit_code == 1
    assert "The user.read permission can't be granted at the whitelist scope." in capsys.readouterr().out
    assert (await cli_session.exec(select(RoleAssignment))).all() == []


async def test_assign_role_the_user_already_holds_exits_and_says_why(
    cli_session: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "global", None)

    with pytest.raises(typer.Exit) as excinfo:
        await roles._assign_role("alice", "admin", "global", None)

    assert excinfo.value.exit_code == 1
    assert "The admin role is already assigned at the global scope." in capsys.readouterr().out
    assert len((await cli_session.exec(select(RoleAssignment))).all()) == 1


async def test_assign_role_objectless_whitelist_scope_no_id_succeeds(cli_session: AsyncSession) -> None:
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "whitelist", None)
    assignment = (await cli_session.exec(select(RoleAssignment))).one()
    assert assignment.scope == "whitelist"
    assert assignment.scope_object_id is None


async def test_assign_role_object_bearing_role_scope_with_id_succeeds(cli_session: AsyncSession) -> None:
    # The role scope is object-bearing: delegating management of one role (issue #490) is done with
    # --scope role --scope-object-id <role id>. This is the documented delegation command; the id is
    # stored verbatim (scope_object_id is polymorphic, not a foreign key).
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "role", "5")
    assignment = (await cli_session.exec(select(RoleAssignment))).one()
    assert assignment.scope == "role"
    assert assignment.scope_object_id == "5"


async def test_assign_role_object_bearing_group_scope_with_id_succeeds(cli_session: AsyncSession) -> None:
    # Delegating management of one group: --scope group --scope-object-id <group id>.
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "group", "5")
    assignment = (await cli_session.exec(select(RoleAssignment))).one()
    assert assignment.scope == "group"
    assert assignment.scope_object_id == "5"


async def test_assign_role_unknown_plugin_exits_and_persists_nothing(cli_session: AsyncSession) -> None:
    await _seed_user_and_role(cli_session)
    # A mistyped plugin name would store a grant that reaches no plugin.
    with pytest.raises(typer.Exit) as excinfo:
        await roles._assign_role("alice", "admin", "plugin", "slak")
    assert excinfo.value.exit_code == 1
    assert (await cli_session.exec(select(RoleAssignment))).all() == []


async def test_assign_role_objectless_whitelist_scope_with_id_exits(cli_session: AsyncSession) -> None:
    await _seed_user_and_role(cli_session)
    # whitelist is objectless — passing --scope-object-id is a contradiction and must be rejected
    # cleanly (not an uncaught InvalidScopeObjectId), and must persist no row.
    with pytest.raises(typer.Exit):
        await roles._assign_role("alice", "admin", "whitelist", "42")
    assert (await cli_session.exec(select(RoleAssignment))).all() == []


async def test_assign_role_attributes_its_audit_event_to_the_cli(
    cli_session: AsyncSession, audit_events: AuditEventsFetcher
) -> None:
    await _seed_user_and_role(cli_session)

    await roles._assign_role("alice", "admin", "global", None)

    (event,) = await audit_events()
    assert (event.category, event.action) == ("role", "assigned")
    assert (event.source, event.actor_type, event.actor_label) == ("cli", "system", "cli")


async def _get_active_assignments(session: AsyncSession) -> list[tuple[str, str | None]]:
    rows = (await session.exec(select(RoleAssignment).where(RoleAssignment.is_deleted == False))).all()
    return sorted((row.scope, row.scope_object_id) for row in rows)


async def test_revoke_role_removes_the_assignment_and_records_the_event(
    cli_session: AsyncSession, audit_events: AuditEventsFetcher, capsys: pytest.CaptureFixture[str]
) -> None:
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "global", None)
    capsys.readouterr()

    await roles._revoke_role("alice", "admin", "global", None)

    assert "Revoked role 'admin' from alice (scope: global)." in capsys.readouterr().out

    assert await _get_active_assignments(cli_session) == []
    events = [(e.category, e.action) for e in await audit_events()]
    assert events == [("role", "assigned"), ("role", "unassigned")]


async def test_revoke_role_at_an_object_leaves_the_other_assignments(cli_session: AsyncSession) -> None:
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "global", None)
    await roles._assign_role("alice", "admin", "plugin", "slack")
    await roles._assign_role("alice", "admin", "plugin", "compose")

    await roles._revoke_role("alice", "admin", "plugin", "slack")

    assert await _get_active_assignments(cli_session) == [("global", None), ("plugin", "compose")]


async def test_revoke_role_not_held_reports_nothing_revoked(
    cli_session: AsyncSession, audit_events: AuditEventsFetcher, capsys: pytest.CaptureFixture[str]
) -> None:
    await _seed_user_and_role(cli_session)

    await roles._revoke_role("alice", "admin", "global", None)

    assert "alice holds no 'admin' assignment at global; nothing revoked." in capsys.readouterr().out
    assert await audit_events() == []


async def test_revoke_role_names_the_scope_object_in_its_messages(
    cli_session: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "plugin", "slack")
    capsys.readouterr()

    await roles._revoke_role("alice", "admin", "plugin", "slack")
    await roles._revoke_role("alice", "admin", "plugin", "slack")

    out = capsys.readouterr().out
    assert "Revoked role 'admin' from alice (scope: plugin:slack)." in out
    assert "alice holds no 'admin' assignment at plugin:slack; nothing revoked." in out


async def test_revoke_role_removes_a_grant_left_on_a_plugin_that_is_not_loaded(cli_session: AsyncSession) -> None:
    await _seed_user_and_role(cli_session)
    user = (await cli_session.exec(select(User))).one()
    role = (await cli_session.exec(select(Role))).one()
    await add_role_assignment(cli_session, user, role, PLUGIN.name, "removed-plugin")

    await roles._revoke_role("alice", "admin", "plugin", "removed-plugin")

    assert await _get_active_assignments(cli_session) == []


async def test_revoke_role_unknown_user_exits(cli_session: AsyncSession) -> None:
    cli_session.add(Role(name="admin"))
    await cli_session.flush()
    with pytest.raises(typer.Exit):
        await roles._revoke_role("ghost", "admin", "global", None)


async def test_revoke_role_unknown_scope_exits(cli_session: AsyncSession) -> None:
    await _seed_user_and_role(cli_session)
    with pytest.raises(typer.Exit):
        await roles._revoke_role("alice", "admin", "corse", "42")


async def test_revoke_role_unknown_role_reports_nothing_revoked(
    cli_session: AsyncSession, audit_events: AuditEventsFetcher, capsys: pytest.CaptureFixture[str]
) -> None:
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "global", None)
    capsys.readouterr()

    await roles._revoke_role("alice", "nope", "global", None)

    assert "alice holds no 'nope' assignment at global; nothing revoked." in capsys.readouterr().out
    assert await _get_active_assignments(cli_session) == [("global", None)]
    assert len(await audit_events()) == 1


async def test_revoke_role_mismatched_object_id_exits_and_revokes_nothing(cli_session: AsyncSession) -> None:
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "global", None)

    with pytest.raises(typer.Exit) as excinfo:
        await roles._revoke_role("alice", "admin", "global", "42")

    assert excinfo.value.exit_code == 1
    assert await _get_active_assignments(cli_session) == [("global", None)]


async def test_revoke_role_attributes_its_audit_event_to_the_cli(
    cli_session: AsyncSession, audit_events: AuditEventsFetcher
) -> None:
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "global", None)

    await roles._revoke_role("alice", "admin", "global", None)

    event = (await audit_events())[-1]
    assert (event.category, event.action) == ("role", "unassigned")
    assert (event.source, event.actor_type, event.actor_label) == ("cli", "system", "cli")


async def test_revoke_global_plugin_user_leaves_only_the_plugin_level_grant(cli_session: AsyncSession) -> None:
    user = User(name="A", username="alice", email="alice@e.com", hashed_password="x")
    cli_session.add(user)
    await cli_session.flush()
    plugin_role = await make_role(cli_session, PLUGIN_USER_ROLE, [PLUGIN_USE.name])
    plugin_role.is_builtin = True
    await add_role_assignment(cli_session, user, plugin_role, GLOBAL.name, None)
    await add_role_assignment(cli_session, user, plugin_role, PLUGIN.name, "compose")

    await roles._revoke_role("alice", PLUGIN_USER_ROLE, "global", None)

    compose = PermissionScopeObject(PLUGIN, "compose").path
    slack = PermissionScopeObject(PLUGIN, "slack").path
    assert await can(user, PLUGIN_USE, PLUGIN, compose, cli_session) is True
    assert await can(user, PLUGIN_USE, PLUGIN, slack, cli_session) is False


async def test_revoke_role_has_replaced_the_permission_cache_token_when_it_returns(
    cli_session: AsyncSession, fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "PERMISSION_CACHE_TTL_SECONDS", 60)
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "global", None)
    token_key = "permissions:permission_cache_token"
    fake_redis.store[token_key] = "0" * 32

    await roles._revoke_role("alice", "admin", "global", None)

    assert fake_redis.store[token_key] != "0" * 32


async def test_revoke_role_replaces_the_permission_cache_token_when_the_cache_is_switched_off(
    cli_session: AsyncSession, fake_redis: FakeRedis
) -> None:
    await _seed_user_and_role(cli_session)
    await roles._assign_role("alice", "admin", "global", None)
    token_key = "permissions:permission_cache_token"
    fake_redis.store[token_key] = "0" * 32

    await roles._revoke_role("alice", "admin", "global", None)

    assert fake_redis.store[token_key] != "0" * 32


def test_replace_permission_cache_token_command_replaces_the_token(
    fake_redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    token_key = "permissions:permission_cache_token"
    fake_redis.store[token_key] = "0" * 32

    roles.replace_permission_cache_token_command()

    assert fake_redis.store[token_key] != "0" * 32
    assert "Replaced the permission cache token." in capsys.readouterr().out


@pytest.mark.usefixtures("refuse_redis_writes")
def test_replace_permission_cache_token_command_exits_non_zero_when_redis_refuses(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(typer.Exit) as exit_info:
        roles.replace_permission_cache_token_command()

    assert exit_info.value.exit_code == 1
    assert "Permission cache token not replaced: Redis did not store it." in capsys.readouterr().out
