"""The stored record of which LMS user a Sparkth user is: its unique keys and its column types."""

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import LmsUserMapping, User
from sparkth.lib.testing import make_user
from sparkth.lib.users import LmsIdentityKind


async def _create_mapping(user: User, session: AsyncSession, **fields: Any) -> LmsUserMapping:
    assert user.id is not None
    defaults: dict[str, Any] = {"plugin_name": "openedx", "identity_kind": LmsIdentityKind.API, "lms_user_id": "lms-1"}
    mapping = LmsUserMapping(user_id=user.id, **(defaults | fields))
    session.add(mapping)
    await session.flush()
    return mapping


async def _get_stored_mapping(mapping: LmsUserMapping, session: AsyncSession) -> LmsUserMapping:
    mapping_id = mapping.id
    session.expunge_all()
    loaded = await session.get(LmsUserMapping, mapping_id)
    assert loaded is not None
    return loaded


async def test_two_active_mappings_of_one_lms_user_are_refused(session: AsyncSession) -> None:
    first = await make_user(session, "first")
    second = await make_user(session, "second")
    await _create_mapping(first, session)

    with pytest.raises(IntegrityError):
        await _create_mapping(second, session)


async def test_two_active_mappings_of_one_user_are_refused(session: AsyncSession) -> None:
    user = await make_user(session, "first")
    await _create_mapping(user, session, lms_user_id="lms-1")

    with pytest.raises(IntegrityError):
        await _create_mapping(user, session, lms_user_id="lms-2")


async def test_a_soft_deleted_mapping_frees_both_keys(session: AsyncSession) -> None:
    first = await make_user(session, "first")
    second = await make_user(session, "second")
    mapping = await _create_mapping(first, session)

    mapping.soft_delete()
    await session.flush()

    await _create_mapping(second, session, lms_user_id="lms-1")
    await _create_mapping(first, session, lms_user_id="lms-2")


async def test_a_user_holds_an_lti_and_an_api_mapping_on_one_lms(session: AsyncSession) -> None:
    user = await make_user(session, "first")

    await _create_mapping(user, session, identity_kind=LmsIdentityKind.LTI)
    await _create_mapping(user, session, identity_kind=LmsIdentityKind.API)


async def test_a_user_holds_mappings_on_several_lmses(session: AsyncSession) -> None:
    user = await make_user(session, "first")

    for plugin_name in ("openedx", "canvas", "moodle"):
        await _create_mapping(user, session, plugin_name=plugin_name)


async def test_credentials_load_back_as_stored(session: AsyncSession) -> None:
    user = await make_user(session, "first")
    mapping = await _create_mapping(user, session, credentials={"access_token": "s3cret"})

    loaded = await _get_stored_mapping(mapping, session)

    assert loaded.credentials == {"access_token": "s3cret"}


async def test_credentials_load_back_as_none_when_not_set(session: AsyncSession) -> None:
    user = await make_user(session, "first")
    mapping = await _create_mapping(user, session)

    loaded = await _get_stored_mapping(mapping, session)

    assert loaded.credentials is None


async def test_credentials_are_not_stored_readable(session: AsyncSession) -> None:
    user = await make_user(session, "first")
    mapping = await _create_mapping(user, session, credentials={"access_token": "s3cret"})

    connection = await session.connection()
    result = await connection.execute(
        text("SELECT credentials FROM lms_user_mapping WHERE id = :id"), {"id": mapping.id}
    )
    stored = result.scalar_one()

    assert "s3cret" not in stored
    assert "access_token" not in stored


def test_repr_does_not_show_the_credentials() -> None:
    mapping = LmsUserMapping(
        plugin_name="openedx",
        identity_kind=LmsIdentityKind.API,
        lms_user_id="lms-1",
        user_id=1,
        credentials={"access_token": "s3cret"},
    )

    assert "s3cret" not in repr(mapping)


async def test_identity_kind_loads_back_as_its_member(session: AsyncSession) -> None:
    user = await make_user(session, "first")
    mapping = await _create_mapping(user, session, identity_kind=LmsIdentityKind.LTI)

    loaded = await _get_stored_mapping(mapping, session)

    assert loaded.identity_kind is LmsIdentityKind.LTI


async def test_an_unknown_identity_kind_is_refused(session: AsyncSession) -> None:
    user = await make_user(session, "first")

    with pytest.raises(StatementError):
        await _create_mapping(user, session, identity_kind="typo")
