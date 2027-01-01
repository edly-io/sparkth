"""Search, read and look up users for callers outside user management."""

from collections.abc import Collection

from sqlmodel import col, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.core.users.exceptions import UserNotFound


async def get_usernames(user_ids: Collection[int], session: AsyncSession) -> dict[int, str]:
    """Map each id in ``user_ids`` that belongs to a user to that user's username."""
    if not user_ids:
        return {}
    rows = await session.exec(select(User.id, User.username).where(col(User.id).in_(user_ids)))
    return {user_id: username for user_id, username in rows if user_id is not None}


async def list_users(
    identifier: str | None, user_ids: set[int] | None, session: AsyncSession, *, limit: int, offset: int
) -> list[User]:
    """Return a page of active users ordered by username.

    Args:
        identifier: Text a user's name, username or email must contain, ignoring case, with ``%`` and
            ``_`` as plain characters. ``None`` or empty leaves this filter off.
        user_ids: The users to keep, or ``None`` to keep every user.
        session: The database session to read through.
        limit: The most users to return.
        offset: How many users to skip.

    Returns:
        The users on the page, empty when none match.
    """
    query = select(User).where(col(User.is_deleted).is_(False))
    if user_ids is not None:
        query = query.where(col(User.id).in_(user_ids))
    if identifier:
        query = query.where(
            or_(
                col(User.name).icontains(identifier, autoescape=True),
                col(User.username).icontains(identifier, autoescape=True),
                col(User.email).icontains(identifier, autoescape=True),
            )
        )
    rows = await session.exec(query.order_by(col(User.username), col(User.id)).limit(limit).offset(offset))
    return list(rows)


async def get_user(user_id: int, session: AsyncSession) -> User:
    """Return the active user with ``user_id``, raising when there is none."""
    user = await session.get(User, user_id)
    if user is None or user.is_deleted:
        raise UserNotFound(user_id)
    return user


async def get_user_by_username(username: str, session: AsyncSession) -> User | None:
    """Return the user with this username, or ``None`` when no user has it."""
    result = await session.exec(select(User).where(User.username == username))
    return result.one_or_none()
