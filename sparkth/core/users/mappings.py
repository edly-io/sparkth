"""The record of which LMS user a Sparkth user is: reading, creating and soft-deleting a mapping.

This module was generated with LLM (Claude) assistance.
"""

from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlmodel import col, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.core.models.user_mapping import LmsUserMapping
from sparkth.core.users.enums import LmsIdentityKind
from sparkth.core.users.exceptions import LmsUserAlreadyMapped, UserAlreadyMappedToLms
from sparkth.core.users.types import LmsUserMappingConflict
from sparkth.lib.audit import record_event, record_event_now
from sparkth.lib.audit.events import (
    AuditChange,
    AuditOutcome,
    AuditTarget,
    LmsUserMappingCreatedAuditEvent,
    LmsUserMappingDeletedAuditEvent,
)
from sparkth.lib.log import get_logger

logger = get_logger(__name__)


def _create_audit_snapshot(
    plugin_name: str, identity_kind: LmsIdentityKind, lms_user_mapping_id: int | None
) -> dict[str, str | int]:
    snapshot: dict[str, str | int] = {"plugin_name": plugin_name, "identity_kind": identity_kind.value}
    if lms_user_mapping_id is not None:
        snapshot["lms_user_mapping_id"] = lms_user_mapping_id
    return snapshot


async def get_lms_user_mapping_by_lms_user_id_or_none(
    plugin_name: str, identity_kind: LmsIdentityKind, lms_user_id: str, session: AsyncSession
) -> LmsUserMapping | None:
    """Get the active mapping by the id the LMS gave.

    This is the lookup that answers which Sparkth user an LMS user is. A mapping whose user is soft-deleted or no
    longer exists is left out.

    Args:
        plugin_name: The name of the plugin of the LMS.
        identity_kind: Which kind of id ``lms_user_id`` is.
        lms_user_id: The id the LMS gave the person.
        session: The database session to read through.

    Returns:
        The mapping, or None when there is none.
    """
    result = await session.exec(
        select(LmsUserMapping)
        .join(User, col(User.id) == col(LmsUserMapping.user_id))
        .where(
            LmsUserMapping.plugin_name == plugin_name,
            LmsUserMapping.identity_kind == identity_kind,
            LmsUserMapping.lms_user_id == lms_user_id,
            col(LmsUserMapping.is_deleted) == False,
            col(User.is_deleted) == False,
        )
    )
    return result.one_or_none()


async def get_lms_user_mapping_by_user_id_or_none(
    plugin_name: str, identity_kind: LmsIdentityKind, user_id: int, session: AsyncSession
) -> LmsUserMapping | None:
    """Get the active mapping by the Sparkth user.

    This is the lookup that answers which LMS account a user acts as, and gives its tokens on an ``api`` mapping.
    A mapping whose user is soft-deleted or no longer exists is left out.

    Args:
        plugin_name: The name of the plugin of the LMS.
        identity_kind: Which kind of mapping to get.
        user_id: The Sparkth user.
        session: The database session to read through.

    Returns:
        The mapping, or None when there is none.
    """
    result = await session.exec(
        select(LmsUserMapping)
        .join(User, col(User.id) == col(LmsUserMapping.user_id))
        .where(
            LmsUserMapping.plugin_name == plugin_name,
            LmsUserMapping.identity_kind == identity_kind,
            LmsUserMapping.user_id == user_id,
            col(LmsUserMapping.is_deleted) == False,
            col(User.is_deleted) == False,
        )
    )
    return result.one_or_none()


async def _get_lms_user_mapping_conflicts(
    mapping: LmsUserMapping, session: AsyncSession
) -> list[LmsUserMappingConflict]:
    """Get the conflicts of a mapping: the active mappings that hold either of its keys.

    Args:
        mapping: The mapping whose LMS user and Sparkth user to look for.
        session: The database session to read through.

    Returns:
        The conflicts found, and an empty list when neither key is held.
    """
    result = await session.exec(
        select(LmsUserMapping, col(User.is_deleted))
        .outerjoin(User, col(User.id) == col(LmsUserMapping.user_id))
        .where(
            LmsUserMapping.plugin_name == mapping.plugin_name,
            LmsUserMapping.identity_kind == mapping.identity_kind,
            or_(col(LmsUserMapping.lms_user_id) == mapping.lms_user_id, col(LmsUserMapping.user_id) == mapping.user_id),
            col(LmsUserMapping.is_deleted) == False,
        )
    )
    # is_deleted is None when the user row no longer exists, so only False is active.
    return [LmsUserMappingConflict(held, is_deleted is False) for held, is_deleted in result.all()]


async def _record_refused_create(
    plugin_name: str, identity_kind: LmsIdentityKind, user_id: int, error_detail: str
) -> None:
    """Record a refused create as ``denied`` in a transaction of its own, and log it.

    Args:
        plugin_name: The name of the plugin of the LMS.
        identity_kind: The kind of the refused mapping.
        user_id: The Sparkth user the mapping was refused for.
        error_detail: The fixed text that says which side conflicted, and holds no LMS identity.
    """
    logger.warning(
        "Refused an LMS user mapping for user %s on %s (%s): %s",
        user_id,
        plugin_name,
        identity_kind.value,
        error_detail,
    )
    await record_event_now(
        LmsUserMappingCreatedAuditEvent(
            outcome=AuditOutcome.DENIED,
            error_detail=error_detail,
            target=AuditTarget(type="user", id=str(user_id)),
            change=AuditChange(new=_create_audit_snapshot(plugin_name, identity_kind, None)),
        )
    )


def _create_conflict_exception(
    mapping: LmsUserMapping, conflicts: list[LmsUserMappingConflict]
) -> LmsUserAlreadyMapped | UserAlreadyMappedToLms:
    """Create the exception that says which side of a mapping is taken.

    The LMS user's side is reported when both sides conflict.

    Args:
        mapping: The mapping to refuse.
        conflicts: The conflicts that refuse it, at least one.

    Returns:
        The exception of the side that is taken, for the LMS user or for the Sparkth user.
    """
    if any(conflict.mapping.lms_user_id == mapping.lms_user_id for conflict in conflicts):
        return LmsUserAlreadyMapped(mapping.plugin_name, mapping.identity_kind)
    return UserAlreadyMappedToLms(mapping.plugin_name, mapping.identity_kind, mapping.user_id)


async def _create_lms_user_mapping_row(mapping: LmsUserMapping, session: AsyncSession) -> LmsUserMapping:
    """Create the mapping row inside a savepoint, so a refused row leaves the caller's transaction usable.

    Args:
        mapping: The mapping to create.
        session: The database session to write through.

    Returns:
        The mapping, now stored.

    Raises:
        IntegrityError: The database refuses the row.
    """
    async with session.begin_nested():
        session.add(mapping)
        await session.flush()
    return mapping


async def _soft_delete_conflicts_and_create_lms_user_mapping_row(
    mapping: LmsUserMapping, conflicts: list[LmsUserMappingConflict], session: AsyncSession
) -> LmsUserMapping:
    """Soft-delete the conflicting mappings, then create the mapping row, all or nothing.

    - Any mapping that still conflicts refuses the row, whatever the state of its Sparkth user.
    - When the row is refused, the soft-deletes and their audit records are undone.

    Args:
        mapping: The mapping to create.
        conflicts: The conflicts whose mappings are soft-deleted first, all of soft-deleted or missing users.
        session: The database session to write through.

    Returns:
        The mapping, now stored.

    Raises:
        LmsUserAlreadyMapped: Another active mapping holds the LMS user.
        UserAlreadyMappedToLms: Another active mapping holds the Sparkth user.
        IntegrityError: The database refuses the row and no mapping conflicts.
    """
    logger.warning(
        "Soft-deleting LMS user mappings %s of deleted users to create one for user %s on %s (%s)",
        [conflict.mapping.id for conflict in conflicts],
        mapping.user_id,
        mapping.plugin_name,
        mapping.identity_kind.value,
    )
    async with session.begin_nested():
        for conflict in conflicts:
            await soft_delete_lms_user_mapping(conflict.mapping, session)
        try:
            return await _create_lms_user_mapping_row(mapping, session)
        except IntegrityError:
            retry_conflicts = await _get_lms_user_mapping_conflicts(mapping, session)
            if not retry_conflicts:
                raise
        # Raised inside the savepoint to undo the soft-deletes, and outside the except to chain no IntegrityError.
        raise _create_conflict_exception(mapping, retry_conflicts)


async def _create_lms_user_mapping_row_replacing_deleted_users(
    mapping: LmsUserMapping, session: AsyncSession
) -> LmsUserMapping:
    """Create the mapping row, soft-deleting the mappings of deleted users that are in its way.

    - The mapping of a Sparkth user that is not deleted refuses the row, and nothing is soft-deleted.
    - When only mappings of soft-deleted or missing users conflict, those mappings are soft-deleted and the row is
      tried once more.

    Args:
        mapping: The mapping to create.
        session: The database session to write through.

    Returns:
        The mapping, now stored.

    Raises:
        LmsUserAlreadyMapped: Another active mapping holds the LMS user.
        UserAlreadyMappedToLms: Another active mapping holds the Sparkth user.
        IntegrityError: The database refuses the row and no mapping conflicts.
    """
    try:
        return await _create_lms_user_mapping_row(mapping, session)
    except IntegrityError:
        conflicts = await _get_lms_user_mapping_conflicts(mapping, session)
        if not conflicts:
            raise
    # Outside the except block, so a refusal chains no IntegrityError.
    active_user_conflicts = [conflict for conflict in conflicts if conflict.is_user_active]
    if active_user_conflicts:
        raise _create_conflict_exception(mapping, active_user_conflicts)
    return await _soft_delete_conflicts_and_create_lms_user_mapping_row(mapping, conflicts, session)


async def create_lms_user_mapping(
    plugin_name: str,
    identity_kind: LmsIdentityKind,
    lms_user_id: str,
    user_id: int,
    session: AsyncSession,
    *,
    lms_username: str | None = None,
    lms_email: str | None = None,
    credentials: dict[str, Any] | None = None,
) -> LmsUserMapping:
    """Create the mapping between a Sparkth user and an LMS user.

    Nothing is merged into an existing mapping, and the new one is flushed without committing.

    - ``credentials`` are stored on an ``api`` mapping only.
    - The mapping of a Sparkth user that is not deleted refuses the create, and the LMS user's side is reported first.
    - When only mappings of soft-deleted or missing users conflict, those mappings are soft-deleted and lose their
      credentials, and the create is tried once more.
    - Any conflict on that second try refuses the create, whatever the state of the mapping's user.
    - A refused create soft-deletes nothing.

    Args:
        plugin_name: The name of the plugin of the LMS.
        identity_kind: Which kind of id ``lms_user_id`` is.
        lms_user_id: The id the LMS gives the person.
        user_id: The Sparkth user.
        session: The database session to write through.
        lms_username: The username on the LMS, for display.
        lms_email: The email address on the LMS, for display.
        credentials: The tokens of the LMS account.

    Returns:
        The new mapping.

    Raises:
        ValueError: ``credentials`` are given for an ``lti`` mapping.
        LmsUserAlreadyMapped: The LMS user already has an active mapping of this kind.
        UserAlreadyMappedToLms: The Sparkth user already has an active mapping of this kind on this LMS.
        IntegrityError: The database refuses the row and no mapping conflicts.
    """
    if credentials is not None and identity_kind == LmsIdentityKind.LTI:
        raise ValueError("Credentials are stored on an api mapping only")
    mapping = LmsUserMapping(
        plugin_name=plugin_name,
        identity_kind=identity_kind,
        lms_user_id=lms_user_id,
        user_id=user_id,
        lms_username=lms_username,
        lms_email=lms_email,
        credentials=credentials,
    )
    # Every savepoint is closed when a refusal arrives here, so recording it commits nothing of the refused create.
    try:
        mapping = await _create_lms_user_mapping_row_replacing_deleted_users(mapping, session)
    except LmsUserAlreadyMapped:
        await _record_refused_create(plugin_name, identity_kind, user_id, "lms user already mapped")
        raise
    except UserAlreadyMappedToLms:
        await _record_refused_create(plugin_name, identity_kind, user_id, "sparkth user already mapped to lms")
        raise
    except IntegrityError:
        logger.error(
            "Could not create an LMS user mapping for user %s on %s (%s): the database refused the row",
            user_id,
            plugin_name,
            identity_kind.value,
        )
        raise
    await record_event(
        session,
        LmsUserMappingCreatedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            target=AuditTarget(type="user", id=str(user_id)),
            change=AuditChange(new=_create_audit_snapshot(plugin_name, identity_kind, mapping.id)),
        ),
    )
    return mapping


async def soft_delete_lms_user_mapping(mapping: LmsUserMapping, session: AsyncSession) -> None:
    """Soft-delete a mapping and clear its credentials.

    The row and its display values stay, and the change is flushed without committing. A mapping that is already
    deleted is left as it is and records nothing.

    Args:
        mapping: The mapping to delete.
        session: The database session to write through.
    """
    if mapping.is_deleted:
        return
    mapping.soft_delete()
    mapping.credentials = None
    session.add(mapping)
    await record_event(
        session,
        LmsUserMappingDeletedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            target=AuditTarget(type="user", id=str(mapping.user_id)),
            change=AuditChange(old=_create_audit_snapshot(mapping.plugin_name, mapping.identity_kind, mapping.id)),
        ),
    )
    await session.flush()
