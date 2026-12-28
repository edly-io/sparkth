"""Tests for the database engine configuration and the commit handlers of a session."""

from functools import partial

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.db import _create_engine, add_after_commit_handler, add_before_commit_handler
from sparkth.core.models.user import User


def test_a_postgres_engine_keeps_a_small_pool() -> None:
    pool = _create_engine("postgresql://localhost/foo").pool

    assert isinstance(pool, QueuePool)
    assert pool.size() == 3
    assert pool._max_overflow == 2
    assert pool._recycle == 1800


def _create_user(username: str = "foo") -> User:
    return User(name="Foo", username=username, email=f"{username}@example.com")


async def _record_call(calls: list[str], label: str = "ran") -> None:
    calls.append(label)


async def _record_call_then_raise(calls: list[str]) -> None:
    calls.append("failed")
    raise RuntimeError("handler failed")


def _raise_commit_error(_sync_session: Session) -> None:
    raise RuntimeError("commit failed")


async def _get_committed_user_or_none(username: str, session: AsyncSession) -> User | None:
    # The test sessions share one connection, so only a rollback tells committed rows from flushed ones.
    await session.rollback()
    result = await session.exec(select(User).where(User.username == username))
    return result.first()


async def test_commit_awaits_an_added_after_commit_handler(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(partial(_record_call, calls), session)

    await session.commit()

    assert calls == ["ran"]


async def test_an_after_commit_handler_runs_after_the_rows_are_committed(session: AsyncSession) -> None:
    calls: list[str] = []
    # The session sends this event once the database has committed.
    event.listen(session.sync_session, "after_commit", lambda _sync_session: calls.append("committed"))
    session.add(_create_user())
    add_after_commit_handler(partial(_record_call, calls), session)

    await session.commit()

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
    # The session sends this event after the before-commit handlers, as its commit starts.
    event.listen(session.sync_session, "before_commit", _raise_commit_error)
    session.add(_create_user())
    add_before_commit_handler(partial(_record_call, calls, "before"), session)
    add_after_commit_handler(partial(_record_call, calls, "after"), session)

    with pytest.raises(RuntimeError, match="commit failed"):
        await session.commit()

    assert calls == ["before"]


async def test_an_after_commit_handler_added_twice_runs_once(session: AsyncSession) -> None:
    calls: list[str] = []
    handler = partial(_record_call, calls)
    add_after_commit_handler(handler, session)
    add_after_commit_handler(handler, session)

    await session.commit()

    assert calls == ["ran"]


async def test_after_commit_handlers_run_in_the_order_they_were_added(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(partial(_record_call, calls, "first"), session)
    add_after_commit_handler(partial(_record_call, calls, "second"), session)

    await session.commit()

    assert calls == ["first", "second"]


async def test_an_after_commit_handler_that_raises_fails_the_commit_after_the_rows_are_committed(
    session: AsyncSession,
) -> None:
    calls: list[str] = []
    session.add(_create_user())
    add_after_commit_handler(partial(_record_call_then_raise, calls), session)
    add_after_commit_handler(partial(_record_call, calls, "second"), session)

    with pytest.raises(RuntimeError, match="handler failed"):
        await session.commit()

    assert calls == ["failed"]
    assert await _get_committed_user_or_none("foo", session) is not None


async def test_an_after_commit_handler_added_from_a_session_listener_is_awaited(session: AsyncSession) -> None:
    calls: list[str] = []
    handler = partial(_record_call, calls)
    # A session listener receives the sync session.
    event.listen(
        session.sync_session,
        "after_flush",
        lambda sync_session, _flush_context: add_after_commit_handler(handler, sync_session),
    )
    session.add(_create_user())

    await session.commit()

    assert calls == ["ran"]


async def test_a_session_without_handlers_commits(session: AsyncSession) -> None:
    session.add(_create_user())

    await session.commit()

    assert await _get_committed_user_or_none("foo", session) is not None


async def test_a_before_commit_handler_runs_before_the_rows_are_committed(session: AsyncSession) -> None:
    calls: list[str] = []
    # The session sends this event once the database has committed.
    event.listen(session.sync_session, "after_commit", lambda _sync_session: calls.append("committed"))
    session.add(_create_user())
    add_before_commit_handler(partial(_record_call, calls), session)

    await session.commit()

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
    session.add(_create_user())
    add_before_commit_handler(partial(_record_call_then_raise, calls), session)
    add_before_commit_handler(partial(_record_call, calls, "second"), session)
    add_after_commit_handler(partial(_record_call, calls, "after"), session)

    with pytest.raises(RuntimeError, match="handler failed"):
        await session.commit()

    assert calls == ["failed"]
    assert await _get_committed_user_or_none("foo", session) is None


async def test_a_before_commit_handler_added_during_the_commits_own_flush_is_awaited(session: AsyncSession) -> None:
    calls: list[str] = []
    handler = partial(_record_call, calls)
    # A session listener receives the sync session.
    event.listen(
        session.sync_session,
        "after_flush",
        lambda sync_session, _flush_context: add_before_commit_handler(handler, sync_session),
    )
    session.add(_create_user())

    await session.commit()

    assert calls == ["ran"]


async def test_before_commit_handlers_run_before_after_commit_handlers(session: AsyncSession) -> None:
    calls: list[str] = []
    add_after_commit_handler(partial(_record_call, calls, "after"), session)
    add_before_commit_handler(partial(_record_call, calls, "before"), session)

    await session.commit()

    assert calls == ["before", "after"]


async def test_a_before_commit_handler_added_twice_runs_once(session: AsyncSession) -> None:
    calls: list[str] = []
    handler = partial(_record_call, calls)
    add_before_commit_handler(handler, session)
    add_before_commit_handler(handler, session)

    await session.commit()

    assert calls == ["ran"]
