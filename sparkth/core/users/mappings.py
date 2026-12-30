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


async def _get_conflicting_lms_user_mappings(
    plugin_name: str, identity_kind: LmsIdentityKind, lms_user_id: str, user_id: int, session: AsyncSession
) -> list[LmsUserMapping]:
    """Get the active mappings that hold either key, including those of a deleted user.

    Args:
        plugin_name: The name of the plugin of the LMS.
        identity_kind: Which kind of id ``lms_user_id`` is.
        lms_user_id: The LMS user's id to look for.
        user_id: The Sparkth user to look for.
        session: The database session to read through.

    Returns:
        The mappings found, and an empty list when neither key is held.
    """
    result = await session.exec(
        select(LmsUserMapping).where(
            LmsUserMapping.plugin_name == plugin_name,
            LmsUserMapping.identity_kind == identity_kind,
            or_(col(LmsUserMapping.lms_user_id) == lms_user_id, col(LmsUserMapping.user_id) == user_id),
            col(LmsUserMapping.is_deleted) == False,
        )
    )
    return list(result.all())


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
    - An LMS user who already has an active mapping is refused, also when the Sparkth user has one too.
    - Otherwise a Sparkth user who already has an active mapping of this kind on this LMS is refused.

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
        LmsUserAlreadyMapped: The LMS user already has an active mapping.
        UserAlreadyMappedToLms: The Sparkth user already has an active mapping of this kind on this LMS.
    """
    if credentials is not None and identity_kind == LmsIdentityKind.LTI:
        raise ValueError("Credentials are stored on an api mapping only")
    conflicts: list[LmsUserMapping] = []
    try:
        async with session.begin_nested():
            mapping = LmsUserMapping(
                plugin_name=plugin_name,
                identity_kind=identity_kind,
                lms_user_id=lms_user_id,
                user_id=user_id,
                lms_username=lms_username,
                lms_email=lms_email,
                credentials=credentials,
            )
            session.add(mapping)
            await session.flush()
    except IntegrityError:
        conflicts = await _get_conflicting_lms_user_mappings(plugin_name, identity_kind, lms_user_id, user_id, session)
        if not conflicts:
            logger.error(
                "Could not create an LMS user mapping for user %s on %s (%s): the database refused the row",
                user_id,
                plugin_name,
                identity_kind.value,
            )
            raise
    if any(conflict.lms_user_id == lms_user_id for conflict in conflicts):
        await _record_refused_create(plugin_name, identity_kind, user_id, "lms user already mapped")
        raise LmsUserAlreadyMapped(plugin_name, identity_kind)
    if conflicts:
        await _record_refused_create(plugin_name, identity_kind, user_id, "sparkth user already mapped to lms")
        raise UserAlreadyMappedToLms(plugin_name, identity_kind, user_id)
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
