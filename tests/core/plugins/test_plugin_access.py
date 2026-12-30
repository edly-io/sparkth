from typing import cast

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.plugin import Plugin, UserPluginPreference
from sparkth.core.models.user import User
from sparkth.core.plugins.service import get_caller_plugin_access
from sparkth.core.plugins.types import PluginAccess
from sparkth.lib.auth import bind_current_user_id, current_user_id
from sparkth.lib.exceptions.auth import NoAuthenticatedUser
from sparkth.lib.testing import restrict_plugin_use

pytestmark = pytest.mark.usefixtures("default_user_roles")


async def _seed_plugin(session: AsyncSession, name: str, enabled: bool = True) -> Plugin:
    plugin = Plugin(name=name, enabled=enabled)
    session.add(plugin)
    await session.commit()
    await session.refresh(plugin)
    return plugin


async def _seed_user(session: AsyncSession) -> User:
    user = User(id=1, name="U", username="u", email="u@example.com", hashed_password="x")
    session.add(user)
    await session.commit()
    return user


def test_access_refuses_a_switched_off_plugin() -> None:
    assert not PluginAccess(frozenset({"canvas"}), None).permits("canvas")


def test_access_refuses_a_plugin_the_caller_may_not_use() -> None:
    assert not PluginAccess(frozenset(), frozenset({"moodle"})).permits("canvas")


def test_access_with_no_allow_list_permits_every_plugin_that_is_on() -> None:
    assert PluginAccess(frozenset(), None).permits("canvas")


async def test_a_caller_gets_the_plugins_they_switched_off(session: AsyncSession) -> None:
    plugin = await _seed_plugin(session, "canvas")
    user = await _seed_user(session)
    session.add(UserPluginPreference(user_id=cast(int, user.id), plugin_id=cast(int, plugin.id), enabled=False))
    await session.commit()
    bind_current_user_id(1)

    access = await get_caller_plugin_access(session)

    assert access.disabled_plugins == frozenset({"canvas"})
    assert access.allowed_plugins is None


async def test_a_caller_gets_the_plugins_they_may_use(session: AsyncSession) -> None:
    await _seed_user(session)
    await restrict_plugin_use(session, "moodle")
    bind_current_user_id(1)

    access = await get_caller_plugin_access(session)

    assert access.allowed_plugins == frozenset({"moodle"})


async def test_without_a_caller_only_the_system_switch_applies(session: AsyncSession) -> None:
    with pytest.raises(NoAuthenticatedUser):  # precondition: no user leaked from another test
        current_user_id()
    plugin = await _seed_plugin(session, "canvas", False)
    user = await _seed_user(session)
    session.add(UserPluginPreference(user_id=cast(int, user.id), plugin_id=cast(int, plugin.id), enabled=True))
    await session.commit()

    access = await get_caller_plugin_access(session)

    assert access == PluginAccess(frozenset({"canvas"}), None)


async def test_a_caller_with_no_user_row_may_use_no_plugin(session: AsyncSession) -> None:
    bind_current_user_id(99)

    access = await get_caller_plugin_access(session)

    assert access.allowed_plugins == frozenset()
