"""Tests for searching, listing and reading users.
Authored with LLM (Claude) assistance."""

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.users.exceptions import UserNotFound
from sparkth.core.users.lookups import get_user, get_user_by_username, list_users
from sparkth.lib.models import User
from sparkth.lib.testing import make_user


async def test_list_users_orders_by_username(session: AsyncSession) -> None:
    await make_user(session, "bo")
    await make_user(session, "ada")

    assert [user.username for user in await list_users(None, None, session, limit=50, offset=0)] == ["ada", "bo"]


async def test_list_users_treats_wildcards_literally(session: AsyncSession) -> None:
    await make_user(session, "axb")
    await make_user(session, "a_b")

    assert await list_users("%", None, session, limit=50, offset=0) == []
    assert [user.username for user in await list_users("_", None, session, limit=50, offset=0)] == ["a_b"]


@pytest.mark.parametrize(("term", "username"), [("HOPPER", "gh"), ("LIN", "linus"), ("lovelace", "other")])
async def test_list_users_matches_name_username_or_email_ignoring_case(
    term: str, username: str, session: AsyncSession
) -> None:
    session.add_all(
        [
            User(name="Grace Hopper", username="gh", email="gh@example.com", hashed_password="x"),
            User(name="T", username="linus", email="t@example.com", hashed_password="x"),
            User(name="T", username="other", email="ada@lovelace.org", hashed_password="x"),
        ]
    )
    await session.flush()

    assert [user.username for user in await list_users(term, None, session, limit=50, offset=0)] == [username]


async def test_list_users_pages(session: AsyncSession) -> None:
    for username in ["a", "b", "c"]:
        await make_user(session, username)

    assert [user.username for user in await list_users(None, None, session, limit=1, offset=1)] == ["b"]


async def test_list_users_keeps_only_the_named_users(session: AsyncSession) -> None:
    ada = await make_user(session, "ada")
    await make_user(session, "bo")
    assert ada.id is not None

    assert [user.username for user in await list_users(None, {ada.id}, session, limit=50, offset=0)] == ["ada"]


async def test_list_users_pages_over_the_named_users(session: AsyncSession) -> None:
    kept = [await make_user(session, username) for username in ["a", "b", "c"]]
    await make_user(session, "aa")
    kept_ids = {user.id for user in kept if user.id is not None}

    assert [user.username for user in await list_users(None, kept_ids, session, limit=1, offset=1)] == ["b"]


async def test_list_users_skips_soft_deleted(session: AsyncSession) -> None:
    ada = await make_user(session, "ada")
    await make_user(session, "bo")
    ada.soft_delete()
    await session.flush()

    assert [user.username for user in await list_users(None, None, session, limit=50, offset=0)] == ["bo"]


async def test_get_user_returns_the_user(session: AsyncSession) -> None:
    user = await make_user(session, "ada")
    assert user.id is not None

    assert (await get_user(user.id, session)).username == "ada"


async def test_get_user_raises_for_unknown_id(session: AsyncSession) -> None:
    with pytest.raises(UserNotFound):
        await get_user(999999, session)


async def test_get_user_raises_for_soft_deleted_user(session: AsyncSession) -> None:
    user = await make_user(session, "ada")
    assert user.id is not None
    user.soft_delete()
    await session.flush()

    with pytest.raises(UserNotFound):
        await get_user(user.id, session)


async def test_get_user_by_username_returns_the_user(session: AsyncSession) -> None:
    await make_user(session, "lookupuser")
    await make_user(session, "otheruser")

    found = await get_user_by_username("lookupuser", session)

    assert found is not None
    assert found.username == "lookupuser"


async def test_get_user_by_username_returns_none_for_unknown_username(session: AsyncSession) -> None:
    await make_user(session, "otheruser")

    assert await get_user_by_username("nobody-here", session) is None
