"""Tests for creating the account of a user who signs in through an identity provider."""

import pytest
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.core.permissions.models import RoleAssignment
from sparkth.services.users.registration import create_passwordless_user

pytestmark = pytest.mark.usefixtures("existing_user")


async def test_the_account_is_verified_and_has_no_password(session: AsyncSession) -> None:
    user = await create_passwordless_user("Ada Lovelace", "ada", "ada@example.com", session)

    assert user.id is not None
    assert (user.name, user.username, user.email) == ("Ada Lovelace", "ada", "ada@example.com")
    assert user.hashed_password is None
    assert user.email_verified is True
    assert user.email_verified_at is not None


async def test_the_account_holds_the_default_roles(session: AsyncSession) -> None:
    user = await create_passwordless_user("Ada", "ada", "ada@example.com", session)

    assignments = await session.exec(select(RoleAssignment).where(RoleAssignment.user_id == user.id))
    assert len(assignments.all()) == 2


async def test_a_long_name_and_username_are_cut_to_fit(session: AsyncSession) -> None:
    user = await create_passwordless_user("N" * 40, "u" * 40, "long@example.com", session)

    assert user.name == "N" * 30
    assert user.username == "u" * 20


async def test_a_taken_username_gets_a_random_suffix(session: AsyncSession) -> None:
    session.add(User(name="First", username="ada", email="first@example.com"))
    await session.flush()

    user = await create_passwordless_user("Second", "ada", "second@example.com", session)

    assert user.username != "ada"
    assert user.username.startswith("ada")
    assert len(user.username) <= 20
