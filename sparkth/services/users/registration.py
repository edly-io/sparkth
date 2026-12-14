"""Creates the account of a user who signs in through an identity provider instead of a password."""

import secrets
from typing import cast

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.base import utc_now
from sparkth.core.models.user import User
from sparkth.core.permissions.grants import assign_default_roles

# The longest username and name an account can hold.
USERNAME_MAX_LENGTH = 20
NAME_MAX_LENGTH = 30

# How much of a taken username is kept in front of its random suffix.
_SUFFIXED_USERNAME_STEM_LENGTH = 13


async def _get_free_username(preferred: str, session: AsyncSession) -> str:
    """Return ``preferred`` cut to the username length, with a random suffix when another user has it."""
    username = preferred[:USERNAME_MAX_LENGTH]
    result = await session.exec(select(User).where(User.username == username))
    if result.one_or_none() is None:
        return username
    return f"{username[:_SUFFIXED_USERNAME_STEM_LENGTH]}{secrets.token_hex(3)}"


async def create_passwordless_user(name: str, username: str, email: str, session: AsyncSession) -> User:
    """Create an account with no password, a verified email and the default roles, and flush it.

    For a user an identity provider has already authenticated, so the email is taken as verified.
    ``name`` and ``username`` are cut to the lengths an account can hold, and a username another
    user already has gets a random suffix. The caller records the registration and commits.

    Raises:
        RoleNotFound: a default role has not been seeded.
    """
    user = User(
        name=name[:NAME_MAX_LENGTH],
        username=await _get_free_username(username, session),
        email=email,
        hashed_password=None,
        email_verified=True,
        email_verified_at=utc_now(),
    )
    session.add(user)
    await session.flush()
    await assign_default_roles(cast(int, user.id), session)
    return user
