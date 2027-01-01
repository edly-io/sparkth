"""The ``plugin`` scope: a plugin's routes are gated on ``plugin.use`` at ``plugin:<name>``.
Authored with LLM (Claude) assistance."""

from collections.abc import Callable
from typing import cast

import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.role_assignments import validate_plugin_scope_object
from sparkth.core.plugins.exceptions import PluginNotLoaded
from sparkth.lib.permissions import PLUGIN_USE, can, get_permission
from sparkth.lib.permissions.scopes import GLOBAL, PLUGIN, ROLE, PermissionScopeObject
from sparkth.lib.testing import grant_global_permission, grant_permission_at_scope, make_user


async def test_user_holds_nothing_at_a_plugin_without_a_grant(session: AsyncSession) -> None:
    a = await make_user(session, "alice")
    await session.commit()
    assert await can(a, PLUGIN_USE, PLUGIN, PermissionScopeObject(PLUGIN, "slack").path, session) is False


async def test_grant_at_one_plugin_reaches_only_that_plugin(session: AsyncSession) -> None:
    a = await make_user(session, "alice")
    await grant_permission_at_scope(session, cast(int, a.id), PLUGIN_USE.name, PLUGIN, "slack")
    await session.commit()
    assert await can(a, PLUGIN_USE, PLUGIN, PermissionScopeObject(PLUGIN, "slack").path, session) is True
    assert await can(a, PLUGIN_USE, PLUGIN, PermissionScopeObject(PLUGIN, "compose").path, session) is False


async def test_global_grant_reaches_every_plugin(session: AsyncSession) -> None:
    a = await make_user(session, "alice")
    await grant_global_permission(session, cast(int, a.id), PLUGIN_USE.name)
    await session.commit()
    assert await can(a, PLUGIN_USE, PLUGIN, PermissionScopeObject(PLUGIN, "slack").path, session) is True
    assert await can(a, PLUGIN_USE, PLUGIN, PermissionScopeObject(PLUGIN, "open-edx").path, session) is True


async def test_fixed_plugin_gate(session: AsyncSession, gated_client: Callable[..., AsyncClient]) -> None:
    a = await make_user(session, "alice")
    await session.commit()
    dep = PLUGIN_USE.require_for_object(PLUGIN, object_id="slack")
    async with gated_client(dep, a) as client:
        assert (await client.get("/probe")).status_code == 403
    await grant_permission_at_scope(session, cast(int, a.id), PLUGIN_USE.name, PLUGIN, "slack")
    await session.commit()
    async with gated_client(dep, a) as client:
        assert (await client.get("/probe")).status_code == 200


def test_feature_permissions_are_registered() -> None:
    assert get_permission("plugin.use").name == "plugin.use"
    assert get_permission("file.upload").name == "file.upload"


def test_validate_plugin_scope_object_accepts_a_loaded_plugin() -> None:
    validate_plugin_scope_object(PLUGIN, "compose")


def test_validate_plugin_scope_object_refuses_a_plugin_that_is_not_loaded() -> None:
    with pytest.raises(PluginNotLoaded) as excinfo:
        validate_plugin_scope_object(PLUGIN, "compoze")
    assert excinfo.value.name == "compoze"


def test_validate_plugin_scope_object_does_not_check_other_scope_kinds() -> None:
    validate_plugin_scope_object(ROLE, "999")
    validate_plugin_scope_object(GLOBAL, None)


def test_validate_plugin_scope_object_accepts_the_plugin_scope_without_an_object() -> None:
    validate_plugin_scope_object(PLUGIN, None)
