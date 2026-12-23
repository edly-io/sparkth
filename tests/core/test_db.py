"""Tests for database engine configuration."""

import inspect
from collections.abc import Callable
from functools import partial

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.db import CommitHandler, add_after_commit_handler, add_before_commit_handler
from sparkth.core.models.user import User
from sparkth.lib.db import session_scope


def test_engine_has_explicit_pool_config() -> None:
    """Verify the engine is created with explicit pool_size and max_overflow."""
    # Verify the source code contains the pool configuration parameters
    import sparkth.core.db

    source = inspect.getsource(sparkth.core.db)

    # Check that the source code contains the pool configuration parameters
    assert "pool_size=3" in source
    assert "max_overflow=2" in source
    assert "pool_recycle=1800" in source

    # Verify the engine provider builds a usable engine
    from sparkth.core.db import get_engine

    assert get_engine() is not None


def _create_user(username: str = "foo") -> User:
    return User(name="Foo", username=username, email=f"{username}@example.com")


async def _record_call(calls: list[str], label: str = "ran") -> None:
    calls.append(label)


async def _record_call_then_raise(calls: list[str]) -> None:
    calls.append("failed")
    raise RuntimeError("handler failed")


async def _record_user(found: list[User | None], username: str) -> None:
    async with session_scope() as other:
        result = await other.exec(select(User).where(User.username == username))
        found.append(result.first())


def _record_committed(calls: list[str], _sync_session: Session) -> None:
    calls.append("committed")


def _raise_commit_error(_sync_session: Session) -> None:
    raise RuntimeError("commit failed")


def _register_handler(
    add_handler: Callable[[CommitHandler, Session], None],
    handler: CommitHandler,
    sync_session: Session,
    _flush_context: object,
) -> None:
    add_handler(handler, sync_session)


async def test_commit_awaits_a_registered_after_commit_handler(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(partial(_record_call, calls), session)

    await session.commit()

    assert calls == ["ran"]


async def test_an_after_commit_handler_runs_after_the_rows_are_committed(session: AsyncSession) -> None:
    calls: list[str] = []
    record_committed = partial(_record_committed, calls)
    add_after_commit_handler(partial(_record_call, calls), session)

    event.listen(session.sync_session, "after_commit", record_committed)
    try:
        session.add(_create_user())
        await session.commit()
    finally:
        event.remove(session.sync_session, "after_commit", record_committed)

    assert calls == ["committed", "ran"]


async def test_each_commit_awaits_the_after_commit_handler_again(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(partial(_record_call, calls), session)

    await session.commit()
    await session.commit()

    assert calls == ["ran", "ran"]


async def test_a_rollback_awaits_no_after_commit_handler(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(partial(_record_call, calls), session)

    await session.rollback()

    assert calls == []


async def test_a_flush_that_raises_awaits_no_after_commit_handler(session: AsyncSession) -> None:
    calls: list[str] = []
    session.add(_create_user())
    session.add(_create_user())
    add_after_commit_handler(partial(_record_call, calls), session)

    with pytest.raises(IntegrityError):
        await session.commit()

    assert calls == []


async def test_a_commit_that_raises_after_the_flush_awaits_no_after_commit_handler(session: AsyncSession) -> None:
    calls: list[str] = []
    session.add(_create_user())
    add_before_commit_handler(partial(_record_call, calls, "before"), session)
    add_after_commit_handler(partial(_record_call, calls, "after"), session)

    event.listen(session.sync_session, "before_commit", _raise_commit_error)
    try:
        with pytest.raises(RuntimeError, match="commit failed"):
            await session.commit()
    finally:
        event.remove(session.sync_session, "before_commit", _raise_commit_error)

    assert calls == ["before"]


async def test_an_after_commit_handler_registered_twice_runs_once(session: AsyncSession) -> None:
    calls: list[str] = []
    handler = partial(_record_call, calls)
    add_after_commit_handler(handler, session)
    add_after_commit_handler(handler, session)

    await session.commit()

    assert calls == ["ran"]


async def test_after_commit_handlers_run_in_the_order_they_were_registered(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(partial(_record_call, calls, "first"), session)
    add_after_commit_handler(partial(_record_call, calls, "second"), session)

    await session.commit()

    assert calls == ["first", "second"]


async def test_an_after_commit_handler_that_raises_fails_the_commit_after_the_rows_are_committed(
    session: AsyncSession,
) -> None:
    calls: list[str] = []
    found: list[User | None] = []
    session.add(_create_user())
    add_after_commit_handler(partial(_record_call_then_raise, calls), session)
    add_after_commit_handler(partial(_record_call, calls, "second"), session)

    with pytest.raises(RuntimeError, match="handler failed"):
        await session.commit()

    await session.rollback()
    await _record_user(found, "foo")
    assert found[0] is not None
    assert calls == ["failed"]


async def test_an_after_commit_handler_registered_from_a_session_listener_is_awaited(session: AsyncSession) -> None:
    calls: list[str] = []
    register_handler = partial(_register_handler, add_after_commit_handler, partial(_record_call, calls))

    event.listen(session.sync_session, "after_flush", register_handler)
    try:
        session.add(_create_user())
        await session.commit()
    finally:
        event.remove(session.sync_session, "after_flush", register_handler)

    assert calls == ["ran"]


async def test_a_session_without_handlers_commits(session: AsyncSession) -> None:
    session.add(_create_user())

    await session.commit()

    async with session_scope() as other:
        assert (await other.exec(select(User).where(User.username == "foo"))).first() is not None


async def test_a_before_commit_handler_runs_before_the_rows_are_committed(session: AsyncSession) -> None:
    calls: list[str] = []
    record_committed = partial(_record_committed, calls)
    add_before_commit_handler(partial(_record_call, calls), session)

    event.listen(session.sync_session, "after_commit", record_committed)
    try:
        session.add(_create_user())
        await session.commit()
    finally:
        event.remove(session.sync_session, "after_commit", record_committed)

    assert calls == ["ran", "committed"]


async def test_each_commit_awaits_the_before_commit_handler_again(session: AsyncSession) -> None:
    calls: list[str] = []
    add_before_commit_handler(partial(_record_call, calls), session)

    await session.commit()
    await session.commit()

    assert calls == ["ran", "ran"]


async def test_a_rollback_awaits_no_before_commit_handler(session: AsyncSession) -> None:
    calls: list[str] = []
    add_before_commit_handler(partial(_record_call, calls), session)

    await session.rollback()

    assert calls == []


async def test_a_flush_that_raises_awaits_no_before_commit_handler(session: AsyncSession) -> None:
    calls: list[str] = []
    session.add(_create_user())
    session.add(_create_user())
    add_before_commit_handler(partial(_record_call, calls), session)

    with pytest.raises(IntegrityError):
        await session.commit()

    assert calls == []


async def test_a_before_commit_handler_that_raises_fails_the_commit_and_commits_nothing(session: AsyncSession) -> None:
    calls: list[str] = []
    found: list[User | None] = []
    session.add(_create_user())
    add_before_commit_handler(partial(_record_call_then_raise, calls), session)
    add_before_commit_handler(partial(_record_call, calls, "second"), session)
    add_after_commit_handler(partial(_record_call, calls, "after"), session)

    with pytest.raises(RuntimeError, match="handler failed"):
        await session.commit()

    await session.rollback()
    await _record_user(found, "foo")
    assert calls == ["failed"]
    assert found[0] is None


async def test_a_before_commit_handler_registered_during_the_commits_own_flush_is_awaited(
    session: AsyncSession,
) -> None:
    calls: list[str] = []
    register_handler = partial(_register_handler, add_before_commit_handler, partial(_record_call, calls))

    event.listen(session.sync_session, "after_flush", register_handler)
    try:
        session.add(_create_user())
        await session.commit()
    finally:
        event.remove(session.sync_session, "after_flush", register_handler)

    assert calls == ["ran"]


async def test_before_commit_handlers_run_before_after_commit_handlers(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(partial(_record_call, calls, "after"), session)
    add_before_commit_handler(partial(_record_call, calls, "before"), session)

    await session.commit()

    assert calls == ["before", "after"]


async def test_a_before_commit_handler_registered_twice_runs_once(session: AsyncSession) -> None:
    calls: list[str] = []
    handler = partial(_record_call, calls)
    add_before_commit_handler(handler, session)
    add_before_commit_handler(handler, session)

    await session.commit()

    assert calls == ["ran"]
