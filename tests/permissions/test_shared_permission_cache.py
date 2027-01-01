"""Tests for the shared permission cache, the Redis layer of the permission cache.
Authored with LLM (Claude) assistance."""

import asyncio
import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from typing import NamedTuple

import pytest
from redis.exceptions import RedisError
from sqlalchemy import delete, event, text
from sqlalchemy.orm import Session
from sqlmodel import col
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.cli import roles
from sparkth.core.db import get_engine
from sparkth.core.permissions.cache import (
    cache_shared_user_permission_grants,
    create_permission_cache_write_in_progress_value,
    replace_permission_cache_token,
)
from sparkth.core.permissions.constants import PERMISSION_CACHE_TOKEN_REPLACE_ATTEMPTS
from sparkth.core.permissions.engine import _get_user_permission_grants_from_database
from sparkth.core.permissions.groups import delete_group
from sparkth.core.permissions.models import RoleAssignment
from sparkth.core.permissions.role_assignments import delete_role_assignments_at_object
from sparkth.core.permissions.roles import delete_role, update_role_permissions
from sparkth.core.permissions.types import UserPermissionGrants
from sparkth.lib.cache import get_cache_service
from sparkth.lib.db import session_scope
from sparkth.lib.models import User
from sparkth.lib.permissions import (
    GROUP_READ,
    add_group_member,
    assign_role_to_group,
    assign_role_to_user,
    can,
    remove_group_member,
    revoke_role,
    revoke_role_from_group,
)
from sparkth.lib.permissions.scopes import GLOBAL, GROUP, PermissionScope
from sparkth.lib.settings import get_settings
from sparkth.lib.testing import (
    FakeRedis,
    add_group_role_assignment,
    add_role_assignment,
    assign_through_group,
    count_permission_grant_queries,
    make_role,
    make_user,
    make_user_with_permissions,
    record_statements,
)

# The Redis key of the permission cache token.
TOKEN_KEY = "permissions:permission_cache_token"

# The write-in-progress value, stored at the key of the token while a permission grant write commits.
WRITE_IN_PROGRESS = "write-in-progress"

# A permission cache token that no session created.
OTHER_TOKEN = "0" * 32

# The error logged when Redis stored no new permission cache token.
NOT_REPLACED_MESSAGE = (
    "Permission cache token not replaced: Redis did not store it, entries stay valid until they expire"
)


class FailingRedis(FakeRedis):
    """An in-memory Redis that raises a Redis error on the reads and writes it is told to fail.

    Attributes:
        failing_get_keys: The keys a read of raises.
        failing_set_keys: The keys a write to raises.
        set_failures_left: How many of the next writes raise, whatever their key.
        failed_set_keys: The keys a write to raised for, in order.
    """

    def __init__(self) -> None:
        super().__init__()
        self.failing_get_keys: set[str] = set()
        self.failing_set_keys: set[str] = set()
        self.set_failures_left = 0
        self.failed_set_keys: list[str] = []

    async def get(self, key: str) -> str | None:
        """Get the value at the key, or raise a Redis error when a read of it must fail.

        Args:
            key: The key to read.

        Returns:
            The stored value, or None when the key holds none.

        Raises:
            RedisError: For a key in ``failing_get_keys``.
        """
        if key in self.failing_get_keys:
            raise RedisError("get failed")
        return await super().get(key)

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False) -> bool | None:
        """Set the value at the key, or raise a Redis error and note the key when a write to it must fail.

        Args:
            key: The key to write.
            value: The value to store.
            ex: The seconds the value lives, None for no expiry.
            nx: Store only when the key holds no value.

        Returns:
            True when stored, None when ``nx`` is on and the key holds a value.

        Raises:
            RedisError: For a key in ``failing_set_keys``, or while ``set_failures_left`` is above 0.
        """
        if self.set_failures_left > 0:
            self.set_failures_left -= 1
            self.failed_set_keys.append(key)
            raise RedisError("set failed")
        if key in self.failing_set_keys:
            self.failed_set_keys.append(key)
            raise RedisError("set failed")
        return await super().set(key, value, ex, nx)


class RecordingRedis(FakeRedis):
    """An in-memory Redis that records each call it receives.

    Attributes:
        calls: Every call received, as the name of the call and its key, in order.
    """

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, str]] = []

    async def get(self, key: str) -> str | None:
        """Record a read of the key and get its value.

        Args:
            key: The key to read.

        Returns:
            The stored value, or None when the key holds none.
        """
        self.calls.append(("get", key))
        return await super().get(key)

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False) -> bool | None:
        """Record a write to the key and set its value.

        Args:
            key: The key to write.
            value: The value to store.
            ex: The seconds the value lives, None for no expiry.
            nx: Store only when the key holds no value.

        Returns:
            True when stored, None when ``nx`` is on and the key holds a value.
        """
        self.calls.append(("set", key))
        return await super().set(key, value, ex, nx)

    async def delete(self, key: str) -> int:
        """Record a delete of the key and remove its value.

        Args:
            key: The key to remove.

        Returns:
            1 when a value was removed, else 0.
        """
        self.calls.append(("delete", key))
        return await super().delete(key)


class CheckResult(NamedTuple):
    """The answer of one check and the number of permission grant queries it ran.

    Attributes:
        answer: Whether the check allowed the user.
        permission_grant_queries: How many permission grant queries the check ran.
    """

    answer: bool
    permission_grant_queries: int


@pytest.fixture
def shared_cache(fake_redis: FakeRedis, shared_cache_enabled: None) -> FakeRedis:
    """Route the shared permission cache to an in-memory Redis.

    Returns:
        The in-memory Redis the shared permission cache uses.
    """
    return fake_redis


@pytest.fixture
def failing_redis(monkeypatch: pytest.MonkeyPatch) -> FailingRedis:
    """Route the shared cache service to an in-memory Redis that fails nothing yet.

    Returns:
        The in-memory Redis, with no failure set.
    """
    settings = get_settings()
    redis = FailingRedis()
    monkeypatch.setattr(get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL), "_redis", redis)
    return redis


@pytest.fixture
def recording_redis(monkeypatch: pytest.MonkeyPatch) -> RecordingRedis:
    """Route the shared cache service to an in-memory Redis that records its calls.

    Returns:
        The in-memory Redis, with no call recorded.
    """
    settings = get_settings()
    redis = RecordingRedis()
    monkeypatch.setattr(get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL), "_redis", redis)
    return redis


@pytest.fixture
def unreachable_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the shared cache service at a Redis address that refuses every connection."""
    settings = get_settings()
    cache = get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)
    monkeypatch.setattr(cache, "_redis", None)
    monkeypatch.setattr(cache, "redis_url", "redis://127.0.0.1:1/0")


def _get_entry_key(user_id: int | None) -> str:
    """Get the Redis key of a user's entry.

    Args:
        user_id: The user the entry belongs to.

    Returns:
        The key.
    """
    return f"permissions:user_permission_grants:{user_id}"


async def _get_check_on_new_session(
    user: User, permission_scope: PermissionScope = GLOBAL, scope_path: str | None = None
) -> CheckResult:
    """Check on a new session whether a user holds the group read permission.

    Args:
        user: The user to check.
        permission_scope: The permission scope to check at.
        scope_path: The scope path to check at, or None for an objectless scope.

    Returns:
        The answer and the number of permission grant queries the check ran.
    """
    async with session_scope() as session:
        with record_statements() as statements:
            answer = await can(user, GROUP_READ, permission_scope, scope_path, session)
    return CheckResult(answer, count_permission_grant_queries(statements))


async def _revoke_outside_sparkth(user_id: int) -> None:
    """Revoke a user's role assignments as a direct database edit does, which no session listener sees.

    Args:
        user_id: The user whose role assignments are revoked.
    """
    async with get_engine().begin() as connection:
        await connection.execute(
            text("UPDATE role_assignment SET is_deleted = 1 WHERE user_id = :user_id"), {"user_id": user_id}
        )


async def _get_permission_grants_then_revoke(user_id: int | None, session: AsyncSession) -> UserPermissionGrants:
    """Read a user's permission grants from the database, then revoke their reader role in another session.

    Args:
        user_id: The user whose permission grants are read and whose role is revoked.
        session: The database session to read through.

    Returns:
        The permission grants the user held before the revoke.
    """
    permission_grants = await _get_user_permission_grants_from_database(user_id, session)
    assert user_id is not None
    async with session_scope() as writer:
        await revoke_role(user_id, "reader", GLOBAL, None, writer)
        await writer.commit()
    return permission_grants


def _record_token_key(recorded: list[tuple[str, int | None]], redis: FakeRedis, _session: Session) -> None:
    """Record what the key of the permission cache token holds, and the TTL it was stored with.

    Args:
        recorded: The list the value and its TTL are added to.
        redis: The in-memory Redis to read.
        _session: The session that commits, which this code does not read.
    """
    recorded.append((redis.store[TOKEN_KEY], redis.ttls[TOKEN_KEY]))


@contextmanager
def _record_token_key_at_each_commit(session: AsyncSession, redis: FakeRedis) -> Iterator[list[tuple[str, int | None]]]:
    """Record what the key of the permission cache token holds, with its TTL, at each commit of a session.

    - Commits are recorded while the block is open. The listener is removed when the block exits.
    - The record is made once the rows are committed and before the after-commit handlers run.

    Args:
        session: The session whose commits are recorded.
        redis: The in-memory Redis to read.

    Yields:
        The list that receives one value and its TTL per commit, in order.
    """
    recorded: list[tuple[str, int | None]] = []
    listener = partial(_record_token_key, recorded, redis)
    event.listen(session.sync_session, "after_commit", listener)
    try:
        yield recorded
    finally:
        event.remove(session.sync_session, "after_commit", listener)


async def test_a_second_session_answers_without_a_permission_grant_query(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])

    first = await _get_check_on_new_session(user)
    second = await _get_check_on_new_session(user)

    assert first == CheckResult(True, 1)
    assert second == CheckResult(True, 0)


async def test_the_entry_is_stored_with_the_configured_ttl(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])

    await _get_check_on_new_session(user)

    assert shared_cache.ttls[_get_entry_key(user.id)] == 60


async def test_the_entry_carries_the_token_read_before_the_database(
    session: AsyncSession, shared_cache: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, GLOBAL.name, None)
    await session.commit()

    with monkeypatch.context() as patch:
        patch.setattr(
            "sparkth.core.permissions.engine._get_user_permission_grants_from_database",
            _get_permission_grants_then_revoke,
        )
        during_the_revoke = await _get_check_on_new_session(user)
    after_the_revoke = await _get_check_on_new_session(user)

    assert during_the_revoke.answer is True
    assert _get_entry_key(user.id) in shared_cache.store
    assert after_the_revoke == CheckResult(False, 1)


async def test_a_check_without_a_token_stores_one_and_answers_from_the_database(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    del shared_cache.store[TOKEN_KEY]

    first = await _get_check_on_new_session(user)
    second = await _get_check_on_new_session(user)

    assert TOKEN_KEY in shared_cache.store
    assert first == CheckResult(True, 1)
    assert second == CheckResult(True, 0)


async def test_a_lost_token_makes_the_old_entry_a_miss(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(user)
    first_token = shared_cache.store.pop(TOKEN_KEY)
    assert user.id is not None
    await _revoke_outside_sparkth(user.id)

    result = await _get_check_on_new_session(user)

    assert result.answer is False
    assert shared_cache.store[TOKEN_KEY] != first_token


async def test_a_check_stores_no_entry_when_the_token_cannot_be_stored(
    session: AsyncSession, shared_cache_enabled: None, failing_redis: FailingRedis
) -> None:
    failing_redis.failing_set_keys = {TOKEN_KEY}
    user = await make_user_with_permissions(session, [GROUP_READ.name])

    result = await _get_check_on_new_session(user)

    assert result == CheckResult(True, 1)
    assert failing_redis.store == {}


async def test_an_entry_under_an_older_token_is_not_used(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(user)
    shared_cache.store[TOKEN_KEY] = OTHER_TOKEN
    assert user.id is not None
    await _revoke_outside_sparkth(user.id)

    result = await _get_check_on_new_session(user)

    assert result.answer is False


async def test_a_direct_edit_is_seen_after_the_clear_command(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(user)
    assert user.id is not None
    await _revoke_outside_sparkth(user.id)
    before = await _get_check_on_new_session(user)

    await asyncio.to_thread(roles.clear_permission_cache_command)
    after = await _get_check_on_new_session(user)

    assert before == CheckResult(True, 0)
    assert after.answer is False


async def test_a_user_without_permission_grants_is_answered_from_the_entry(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user(session, "nobody")
    await session.commit()

    first = await _get_check_on_new_session(user)
    second = await _get_check_on_new_session(user)

    assert first == CheckResult(False, 1)
    assert second == CheckResult(False, 0)


@pytest.mark.parametrize(
    "get_value",
    [
        pytest.param(lambda token: "not json", id="not_json"),
        pytest.param(lambda token: "[]", id="not_an_object"),
        pytest.param(lambda token: json.dumps({"permission_grants": {}}), id="no_token"),
        pytest.param(
            lambda token: json.dumps({"permission_cache_token": token, "permission_grants": 5}),
            id="permission_grants_not_an_object",
        ),
        pytest.param(
            lambda token: json.dumps({"permission_cache_token": token, "permission_grants": {"a": "global"}}),
            id="pairs_not_a_list",
        ),
        pytest.param(
            lambda token: json.dumps({"permission_cache_token": token, "permission_grants": {"a": [["global"]]}}),
            id="pair_of_one",
        ),
        pytest.param(
            lambda token: json.dumps({"permission_cache_token": token, "permission_grants": {"a": [[1, None]]}}),
            id="scope_not_a_string",
        ),
        pytest.param(
            lambda token: json.dumps({"permission_cache_token": token, "permission_grants": {"a": [["global", 5]]}}),
            id="object_id_not_a_string",
        ),
    ],
)
async def test_an_entry_in_another_form_is_not_used(
    session: AsyncSession, shared_cache: FakeRedis, get_value: Callable[[str], str]
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(user)
    shared_cache.store[_get_entry_key(user.id)] = get_value(shared_cache.store[TOKEN_KEY])

    result = await _get_check_on_new_session(user)

    assert result == CheckResult(True, 1)


async def test_the_warning_for_an_entry_in_another_form_leaves_out_what_is_stored(
    session: AsyncSession, shared_cache: FakeRedis, caplog: pytest.LogCaptureFixture
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(user)
    token = shared_cache.store[TOKEN_KEY]
    entry = {"permission_cache_token": token, "permission_grants": {GROUP_READ.name: [["course", "course-7", "extra"]]}}
    shared_cache.store[_get_entry_key(user.id)] = json.dumps(entry)

    with caplog.at_level(logging.WARNING):
        await _get_check_on_new_session(user)

    warning = next(message for message in caplog.messages if "not in the expected form" in message)
    assert f"user {user.id}" in warning
    assert "permission_grants" in warning
    assert "course-7" not in warning


async def test_a_session_reads_the_token_again_for_each_user(session: AsyncSession, shared_cache: FakeRedis) -> None:
    alice = await make_user_with_permissions(session, [GROUP_READ.name])
    bob = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(bob)
    assert bob.id is not None
    async with session_scope() as long_session:
        assert await can(alice, GROUP_READ, GLOBAL, None, long_session)
        shared_cache.store[TOKEN_KEY] = OTHER_TOKEN
        await _revoke_outside_sparkth(bob.id)

        assert not await can(bob, GROUP_READ, GLOBAL, None, long_session)


@pytest.mark.usefixtures("shared_cache_enabled")
async def test_a_session_that_wrote_permission_grants_reads_no_entry_and_stores_none(
    session: AsyncSession, recording_redis: RecordingRedis
) -> None:
    user = await make_user(session, "writer")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    recording_redis.calls.clear()
    async with session_scope() as writer:
        await add_role_assignment(writer, user, role, GLOBAL.name, None)

        answer = await can(user, GROUP_READ, GLOBAL, None, writer)

    assert answer is True
    assert recording_redis.calls == []


async def test_a_failing_entry_read_falls_back_to_the_database(
    session: AsyncSession, shared_cache_enabled: None, failing_redis: FailingRedis
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(user)
    failing_redis.failing_get_keys = {_get_entry_key(user.id)}

    result = await _get_check_on_new_session(user)

    assert result == CheckResult(True, 1)


async def test_a_failing_token_read_keeps_the_token_and_the_entries(
    session: AsyncSession, shared_cache_enabled: None, failing_redis: FailingRedis
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(user)
    token = failing_redis.store[TOKEN_KEY]
    failing_redis.failing_get_keys = {TOKEN_KEY}

    during_the_failure = await _get_check_on_new_session(user)
    failing_redis.failing_get_keys = set()
    after_the_failure = await _get_check_on_new_session(user)

    assert during_the_failure == CheckResult(True, 1)
    assert failing_redis.store[TOKEN_KEY] == token
    assert after_the_failure == CheckResult(True, 0)


async def test_a_check_stores_no_entry_when_the_token_read_fails(
    session: AsyncSession, shared_cache_enabled: None, failing_redis: FailingRedis
) -> None:
    alice = await make_user_with_permissions(session, [GROUP_READ.name])
    bob = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(alice)
    failing_redis.failing_get_keys = {TOKEN_KEY}

    result = await _get_check_on_new_session(bob)

    assert result == CheckResult(True, 1)
    assert _get_entry_key(bob.id) not in failing_redis.store


async def test_a_failing_store_falls_back_to_the_database(
    session: AsyncSession, shared_cache_enabled: None, failing_redis: FailingRedis
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    failing_redis.store[TOKEN_KEY] = OTHER_TOKEN
    failing_redis.failing_set_keys = {_get_entry_key(user.id)}

    result = await _get_check_on_new_session(user)

    assert result == CheckResult(True, 1)
    assert _get_entry_key(user.id) not in failing_redis.store


async def test_a_check_makes_no_redis_call_when_the_ttl_is_zero(
    session: AsyncSession, recording_redis: RecordingRedis
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    recording_redis.calls.clear()

    first = await _get_check_on_new_session(user)
    second = await _get_check_on_new_session(user)

    assert (first, second) == (CheckResult(True, 1), CheckResult(True, 1))
    assert recording_redis.calls == []


@pytest.mark.usefixtures("shared_cache_enabled")
async def test_no_entry_is_stored_when_the_ttl_is_zero(
    recording_redis: RecordingRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "PERMISSION_CACHE_TTL_SECONDS", 0)

    await cache_shared_user_permission_grants(1, UserPermissionGrants({}), OTHER_TOKEN)

    assert recording_redis.calls == []


async def test_a_session_stores_no_entry_after_it_wrote_permission_grants(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    alice = await make_user_with_permissions(session, [GROUP_READ.name])
    bob = await make_user(session, "bob")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    async with session_scope() as writer:
        assert await can(alice, GROUP_READ, GLOBAL, None, writer)
        await add_role_assignment(writer, bob, role, GLOBAL.name, None)

        assert await can(bob, GROUP_READ, GLOBAL, None, writer)

    assert _get_entry_key(bob.id) not in shared_cache.store


async def test_a_session_with_an_unflushed_permission_grant_write_reads_the_database(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    alice = await make_user_with_permissions(session, [GROUP_READ.name])
    bob = await make_user(session, "bob")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    await _get_check_on_new_session(alice)
    assert bob.id is not None and role.id is not None
    async with session_scope() as writer:
        writer.add(RoleAssignment(user_id=bob.id, role_id=role.id, scope=GLOBAL.name, scope_object_id=None))

        with record_statements() as statements:
            answer = await can(alice, GROUP_READ, GLOBAL, None, writer)

    assert CheckResult(answer, count_permission_grant_queries(statements)) == CheckResult(True, 1)


async def test_a_session_stores_no_entry_when_the_lost_token_cannot_be_stored(
    session: AsyncSession, shared_cache_enabled: None, failing_redis: FailingRedis
) -> None:
    alice = await make_user_with_permissions(session, [GROUP_READ.name])
    bob = await make_user_with_permissions(session, [GROUP_READ.name])
    async with session_scope() as long_session:
        assert await can(alice, GROUP_READ, GLOBAL, None, long_session)
        del failing_redis.store[TOKEN_KEY]
        failing_redis.failing_set_keys = {TOKEN_KEY}

        assert await can(bob, GROUP_READ, GLOBAL, None, long_session)

    assert _get_entry_key(bob.id) not in failing_redis.store


@pytest.mark.usefixtures("shared_cache_enabled")
async def test_an_entry_read_is_kept_on_the_session(session: AsyncSession, recording_redis: RecordingRedis) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(user)
    recording_redis.calls.clear()
    async with session_scope() as reader:
        assert await can(user, GROUP_READ, GLOBAL, None, reader)
        assert await can(user, GROUP_READ, GLOBAL, None, reader)

    assert [name for name, _ in recording_redis.calls] == ["get", "get"]


async def test_a_check_follows_a_role_assigned_to_the_user(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user(session, "alice")
    await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    assert user.id is not None
    before = await _get_check_on_new_session(user)

    async with session_scope() as writer:
        await assign_role_to_user("reader", user.id, GLOBAL, None, writer)
        await writer.commit()
    after = await _get_check_on_new_session(user)

    assert (before.answer, after.answer) == (False, True)


async def test_a_check_follows_a_role_revoked_from_the_user(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, GLOBAL.name, None)
    await session.commit()
    assert user.id is not None
    before = await _get_check_on_new_session(user)

    async with session_scope() as writer:
        await revoke_role(user.id, "reader", GLOBAL, None, writer)
        await writer.commit()
    after = await _get_check_on_new_session(user)

    assert (before.answer, after.answer) == (True, False)


async def test_a_check_follows_a_user_added_to_a_group(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    group_assignment = await add_group_role_assignment(session, "staff", role, GLOBAL.name, None)
    await session.commit()
    assert user.id is not None
    before = await _get_check_on_new_session(user)

    async with session_scope() as writer:
        await add_group_member(user.id, group_assignment.group_id, writer)
        await writer.commit()
    after = await _get_check_on_new_session(user)

    assert (before.answer, after.answer) == (False, True)


async def test_a_check_follows_a_user_removed_from_a_group(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    membership, _ = await assign_through_group(session, user, role, GLOBAL.name, None)
    await session.commit()
    assert user.id is not None
    before = await _get_check_on_new_session(user)

    async with session_scope() as writer:
        await remove_group_member(user.id, membership.group_id, writer)
        await writer.commit()
    after = await _get_check_on_new_session(user)

    assert (before.answer, after.answer) == (True, False)


async def test_a_check_follows_a_role_assigned_to_a_group(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user(session, "alice")
    await make_role(session, "reader", [GROUP_READ.name])
    other_role = await make_role(session, "other", [])
    membership, _ = await assign_through_group(session, user, other_role, GLOBAL.name, None)
    await session.commit()
    before = await _get_check_on_new_session(user)

    async with session_scope() as writer:
        await assign_role_to_group("reader", membership.group_id, GLOBAL, None, writer)
        await writer.commit()
    after = await _get_check_on_new_session(user)

    assert (before.answer, after.answer) == (False, True)


async def test_a_check_follows_a_role_revoked_from_a_group(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    membership, _ = await assign_through_group(session, user, role, GLOBAL.name, None)
    await session.commit()
    before = await _get_check_on_new_session(user)

    async with session_scope() as writer:
        await revoke_role_from_group(membership.group_id, "reader", GLOBAL, None, writer)
        await writer.commit()
    after = await _get_check_on_new_session(user)

    assert (before.answer, after.answer) == (True, False)


async def test_a_check_follows_a_change_to_a_roles_permissions(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, GLOBAL.name, None)
    await session.commit()
    assert role.id is not None
    before = await _get_check_on_new_session(user)

    async with session_scope() as writer:
        await update_role_permissions(role.id, [], writer)
    after = await _get_check_on_new_session(user)

    assert (before.answer, after.answer) == (True, False)


async def test_a_check_follows_a_deleted_role(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, GLOBAL.name, None)
    await session.commit()
    assert role.id is not None
    before = await _get_check_on_new_session(user)

    async with session_scope() as writer:
        await delete_role(role.id, writer)
    after = await _get_check_on_new_session(user)

    assert (before.answer, after.answer) == (True, False)


async def test_a_check_follows_a_deleted_group(session: AsyncSession, shared_cache: FakeRedis) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    membership, _ = await assign_through_group(session, user, role, GLOBAL.name, None)
    await session.commit()
    before = await _get_check_on_new_session(user)

    async with session_scope() as writer:
        await delete_group(membership.group_id, writer)
    after = await _get_check_on_new_session(user)

    assert (before.answer, after.answer) == (True, False)


async def test_a_check_follows_the_permission_grants_deleted_at_an_object(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name], GROUP.name, "7")
    before = await _get_check_on_new_session(user, GROUP, "group:7")

    async with session_scope() as writer:
        await delete_role_assignments_at_object(GROUP, "7", writer)
        await writer.commit()
    after = await _get_check_on_new_session(user, GROUP, "group:7")

    assert (before.answer, after.answer) == (True, False)


async def test_a_commit_that_wrote_permission_grants_replaces_the_token(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    await _get_check_on_new_session(user)
    token_before = shared_cache.store[TOKEN_KEY]

    async with session_scope() as writer:
        await add_role_assignment(writer, user, role, GLOBAL.name, None)
        await writer.commit()

    assert shared_cache.store[TOKEN_KEY] != token_before


async def test_a_rolled_back_change_replaces_no_token_and_stores_no_entry(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    await _get_check_on_new_session(user)
    store_before = dict(shared_cache.store)

    async with session_scope() as writer:
        await add_role_assignment(writer, user, role, GLOBAL.name, None)
        assert await can(user, GROUP_READ, GLOBAL, None, writer)
        await writer.rollback()

    assert shared_cache.store == store_before


async def test_a_commit_that_wrote_no_permission_grant_replaces_no_token(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(user)
    token_before = shared_cache.store[TOKEN_KEY]

    async with session_scope() as writer:
        await make_user(writer, "bob")
        await writer.commit()

    assert shared_cache.store[TOKEN_KEY] == token_before


async def test_each_commit_of_a_session_that_wrote_permission_grants_replaces_the_token(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    await _get_check_on_new_session(user)
    tokens = [shared_cache.store[TOKEN_KEY]]

    async with session_scope() as writer:
        await add_role_assignment(writer, user, role, GLOBAL.name, None)
        await writer.commit()
        tokens.append(shared_cache.store[TOKEN_KEY])
        await writer.commit()
        tokens.append(shared_cache.store[TOKEN_KEY])

    assert len(set(tokens)) == 3


async def test_a_failing_token_replacement_does_not_fail_the_commit(
    session: AsyncSession, shared_cache_enabled: None, failing_redis: FailingRedis
) -> None:
    user = await make_user(session, "alice")
    await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    assert user.id is not None
    failing_redis.store[TOKEN_KEY] = OTHER_TOKEN
    failing_redis.failing_set_keys = {TOKEN_KEY}

    async with session_scope() as writer:
        await assign_role_to_user("reader", user.id, GLOBAL, None, writer)
        await writer.commit()

    # The write-in-progress value is refused once, then each attempt to replace the token.
    assert failing_redis.failed_set_keys.count(TOKEN_KEY) == 1 + PERMISSION_CACHE_TOKEN_REPLACE_ATTEMPTS
    assert failing_redis.store[TOKEN_KEY] == OTHER_TOKEN
    assert (await _get_check_on_new_session(user)).answer is True


@pytest.mark.usefixtures("shared_cache_enabled", "unreachable_redis")
async def test_an_unreachable_redis_does_not_fail_the_commit(
    session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    user = await make_user(session, "alice")
    await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    assert user.id is not None
    caplog.clear()

    with caplog.at_level(logging.WARNING):
        async with session_scope() as writer:
            await assign_role_to_user("reader", user.id, GLOBAL, None, writer)
            await writer.commit()
    result = await _get_check_on_new_session(user)

    assert caplog.messages.count(NOT_REPLACED_MESSAGE) == 1
    assert result.answer is True


async def test_a_token_replacement_is_tried_again_after_a_refused_write(failing_redis: FailingRedis) -> None:
    failing_redis.store[TOKEN_KEY] = OTHER_TOKEN
    failing_redis.set_failures_left = 2

    replaced = await replace_permission_cache_token()

    assert replaced is True
    assert failing_redis.store[TOKEN_KEY] != OTHER_TOKEN


async def test_a_token_replacement_gives_up_after_three_refused_writes(
    failing_redis: FailingRedis, caplog: pytest.LogCaptureFixture
) -> None:
    failing_redis.store[TOKEN_KEY] = OTHER_TOKEN
    failing_redis.failing_set_keys = {TOKEN_KEY}

    with caplog.at_level(logging.ERROR):
        replaced = await replace_permission_cache_token()

    assert replaced is False
    assert failing_redis.failed_set_keys == [TOKEN_KEY] * 3
    assert caplog.messages.count(NOT_REPLACED_MESSAGE) == 1


@pytest.mark.parametrize("ttl", [0, -1], ids=["zero", "negative"])
async def test_a_commit_that_wrote_permission_grants_replaces_the_token_when_the_ttl_is_zero_or_less(
    session: AsyncSession, fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch, ttl: int
) -> None:
    monkeypatch.setattr(get_settings(), "PERMISSION_CACHE_TTL_SECONDS", ttl)
    user = await make_user(session, "alice")
    await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    assert user.id is not None
    fake_redis.store[TOKEN_KEY] = OTHER_TOKEN

    async with session_scope() as writer:
        await assign_role_to_user("reader", user.id, GLOBAL, None, writer)
        await writer.commit()

    assert fake_redis.store[TOKEN_KEY] != OTHER_TOKEN


async def test_a_marked_commit_stores_the_write_in_progress_value_before_each_commit(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()

    async with session_scope() as writer:
        with _record_token_key_at_each_commit(writer, shared_cache) as recorded:
            await add_role_assignment(writer, user, role, GLOBAL.name, None)
            await writer.commit()
            await writer.commit()

    assert recorded == [(WRITE_IN_PROGRESS, 5), (WRITE_IN_PROGRESS, 5)]
    assert shared_cache.store[TOKEN_KEY] != WRITE_IN_PROGRESS


async def test_a_statement_that_writes_permission_grants_stores_the_write_in_progress_value_before_the_commit(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])

    async with session_scope() as writer:
        with _record_token_key_at_each_commit(writer, shared_cache) as recorded:
            await writer.exec(delete(RoleAssignment).where(col(RoleAssignment.user_id) == user.id))
            await writer.commit()

    assert recorded == [(WRITE_IN_PROGRESS, 5)]
    assert shared_cache.store[TOKEN_KEY] != WRITE_IN_PROGRESS


async def test_a_check_reads_the_database_while_a_write_is_in_progress(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(user)
    forged_entry = json.dumps({"permission_cache_token": WRITE_IN_PROGRESS, "permission_grants": {}})
    shared_cache.store[TOKEN_KEY] = WRITE_IN_PROGRESS
    shared_cache.store[_get_entry_key(user.id)] = forged_entry

    first = await _get_check_on_new_session(user)
    second = await _get_check_on_new_session(user)

    assert (first, second) == (CheckResult(True, 1), CheckResult(True, 1))
    assert shared_cache.store[TOKEN_KEY] == WRITE_IN_PROGRESS
    assert shared_cache.store[_get_entry_key(user.id)] == forged_entry


async def test_a_revoked_user_is_refused_after_a_writer_that_stopped_before_the_replacement(
    session: AsyncSession, shared_cache: FakeRedis
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    await _get_check_on_new_session(user)
    first_token = shared_cache.store[TOKEN_KEY]
    assert user.id is not None
    await create_permission_cache_write_in_progress_value()
    assert (shared_cache.store[TOKEN_KEY], shared_cache.ttls[TOKEN_KEY]) == (WRITE_IN_PROGRESS, 5)
    await _revoke_outside_sparkth(user.id)
    # The in-memory Redis expires nothing, so the test removes the expired value itself.
    del shared_cache.store[TOKEN_KEY]

    result = await _get_check_on_new_session(user)

    assert result.answer is False
    assert shared_cache.store[TOKEN_KEY] not in (WRITE_IN_PROGRESS, first_token)


async def test_a_refused_write_in_progress_value_does_not_fail_the_commit(
    session: AsyncSession, shared_cache_enabled: None, failing_redis: FailingRedis
) -> None:
    user = await make_user(session, "alice")
    await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    assert user.id is not None
    failing_redis.store[TOKEN_KEY] = OTHER_TOKEN
    failing_redis.set_failures_left = 1

    async with session_scope() as writer:
        await assign_role_to_user("reader", user.id, GLOBAL, None, writer)
        await writer.commit()

    assert failing_redis.store[TOKEN_KEY] not in (OTHER_TOKEN, WRITE_IN_PROGRESS)
    assert (await _get_check_on_new_session(user)).answer is True


@pytest.mark.usefixtures("shared_cache_enabled")
async def test_a_commit_that_wrote_no_permission_grant_stores_no_write_in_progress_value(
    session: AsyncSession, recording_redis: RecordingRedis
) -> None:
    await make_user_with_permissions(session, [GROUP_READ.name])
    recording_redis.calls.clear()

    async with session_scope() as writer:
        await make_user(writer, "bob")
        await writer.commit()

    assert recording_redis.calls == []
