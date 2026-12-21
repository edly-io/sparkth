"""Tests for database engine configuration."""

import inspect
from collections.abc import Awaitable, Callable

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, SessionTransaction
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.db import add_after_commit_handler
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


def _create_recorder(calls: list[str], label: str = "ran") -> Callable[[], Awaitable[None]]:
    async def handler() -> None:
        calls.append(label)

    return handler


async def test_commit_awaits_a_registered_handler(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(_create_recorder(calls), session)

    await session.commit()

    assert calls == ["ran"]


async def test_a_handler_runs_after_the_rows_are_committed(session: AsyncSession) -> None:
    found: list[User | None] = []

    async def handler() -> None:
        async with session_scope() as other:
            found.append((await other.exec(select(User).where(User.username == "foo"))).first())

    session.add(_create_user())
    add_after_commit_handler(handler, session)

    await session.commit()

    assert found[0] is not None


async def test_each_commit_awaits_the_handler_again(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(_create_recorder(calls), session)

    await session.commit()
    await session.commit()

    assert calls == ["ran", "ran"]


async def test_a_rollback_awaits_no_handler(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(_create_recorder(calls), session)

    await session.rollback()

    assert calls == []


async def test_a_failed_commit_awaits_no_handler(session: AsyncSession) -> None:
    calls: list[str] = []
    session.add(_create_user())
    session.add(_create_user())
    add_after_commit_handler(_create_recorder(calls), session)

    with pytest.raises(IntegrityError):
        await session.commit()

    assert calls == []


async def test_a_handler_registered_twice_runs_once(session: AsyncSession) -> None:
    calls: list[str] = []
    handler = _create_recorder(calls)
    add_after_commit_handler(handler, session)
    add_after_commit_handler(handler, session)

    await session.commit()

    assert calls == ["ran"]


async def test_handlers_run_in_the_order_they_were_registered(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(_create_recorder(calls, "first"), session)
    add_after_commit_handler(_create_recorder(calls, "second"), session)

    await session.commit()

    assert calls == ["first", "second"]


async def test_a_handler_registered_from_a_session_listener_is_awaited(session: AsyncSession) -> None:
    from sqlalchemy import event

    calls: list[str] = []
    handler = _create_recorder(calls)

    def register_handler(sync_session: Session, _flush_context: SessionTransaction) -> None:
        add_after_commit_handler(handler, sync_session)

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
