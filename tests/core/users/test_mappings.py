"""Tests for reading, creating and soft-deleting the mapping between a Sparkth user and an LMS user.
Authored with LLM (Claude) assistance."""

import logging
import traceback
from functools import partial
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.audit.context import AuditSystemContext, UserActor, audit_context
from sparkth.lib.models import LmsUserMapping
from sparkth.lib.testing import AuditEventsFetcher, make_user
from sparkth.lib.users import (
    LmsIdentityKind,
    LmsUserAlreadyMapped,
    UserAlreadyMappedToLms,
    create_lms_user_mapping,
    get_lms_user_mapping_by_lms_user_id_or_none,
    get_lms_user_mapping_by_user_id_or_none,
    soft_delete_lms_user_mapping,
)

PLUGIN = "openedx"
LMS_USER_ID = "lms-user-77"
LMS_USERNAME = "ada-lms"
LMS_EMAIL = "ada@lms.example"
ACCESS_TOKEN = "tok-123"

# Each side of a conflict: whether the create is for the holder, its LMS user id, the exception and the audit detail.
CONFLICT_SIDES = [
    (False, LMS_USER_ID, LmsUserAlreadyMapped, "lms user already mapped"),
    (True, "lms-other", UserAlreadyMappedToLms, "sparkth user already mapped to lms"),
]


@pytest.fixture
async def user_id(session: AsyncSession) -> int:
    user = await make_user(session, "ada")
    assert user.id is not None
    return user.id


@pytest.fixture
async def other_user_id(session: AsyncSession) -> int:
    user = await make_user(session, "bo")
    assert user.id is not None
    return user.id


@pytest.fixture
async def deleted_user_id(session: AsyncSession) -> int:
    user = await make_user(session, "cy")
    assert user.id is not None
    user.soft_delete()
    await session.flush()
    return user.id


async def _create_mapping_row(
    user_id: int,
    session: AsyncSession,
    *,
    plugin_name: str = PLUGIN,
    identity_kind: LmsIdentityKind = LmsIdentityKind.API,
    lms_user_id: str = LMS_USER_ID,
) -> LmsUserMapping:
    mapping = LmsUserMapping(
        plugin_name=plugin_name, identity_kind=identity_kind, lms_user_id=lms_user_id, user_id=user_id
    )
    session.add(mapping)
    await session.flush()
    return mapping


async def _soft_delete_then_create_competing_row(
    competing_user_id: int, competing_lms_user_id: str, mapping: LmsUserMapping, session: AsyncSession
) -> None:
    await soft_delete_lms_user_mapping(mapping, session)
    await _create_mapping_row(competing_user_id, session, lms_user_id=competing_lms_user_id)


async def _get_mappings(session: AsyncSession) -> list[LmsUserMapping]:
    return list((await session.exec(select(LmsUserMapping))).all())


class TestGetLmsUserMappingByLmsUserId:
    async def test_returns_the_mapping(self, user_id: int, session: AsyncSession) -> None:
        mapping = await _create_mapping_row(user_id, session)
        session.expunge_all()

        found = await get_lms_user_mapping_by_lms_user_id_or_none(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, session)

        assert found is not None
        assert found.id == mapping.id
        assert found.identity_kind == LmsIdentityKind.API

    async def test_returns_none_when_there_is_no_mapping(self, session: AsyncSession) -> None:
        found = await get_lms_user_mapping_by_lms_user_id_or_none(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, session)

        assert found is None

    async def test_returns_none_for_a_soft_deleted_mapping(self, user_id: int, session: AsyncSession) -> None:
        mapping = await _create_mapping_row(user_id, session)
        mapping.soft_delete()
        await session.flush()

        found = await get_lms_user_mapping_by_lms_user_id_or_none(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, session)

        assert found is None

    async def test_returns_none_when_the_user_is_soft_deleted(self, session: AsyncSession) -> None:
        user = await make_user(session, "ada")
        assert user.id is not None
        await _create_mapping_row(user.id, session)
        user.soft_delete()
        await session.flush()

        found = await get_lms_user_mapping_by_lms_user_id_or_none(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, session)

        assert found is None

    async def test_returns_none_when_the_user_no_longer_exists(self, session: AsyncSession) -> None:
        await _create_mapping_row(999999, session)

        found = await get_lms_user_mapping_by_lms_user_id_or_none(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, session)

        assert found is None

    async def test_returns_none_for_another_plugin(self, user_id: int, session: AsyncSession) -> None:
        await _create_mapping_row(user_id, session, plugin_name="openedx")

        found = await get_lms_user_mapping_by_lms_user_id_or_none("canvas", LmsIdentityKind.API, LMS_USER_ID, session)

        assert found is None

    async def test_returns_none_for_another_identity_kind(self, user_id: int, session: AsyncSession) -> None:
        await _create_mapping_row(user_id, session, identity_kind=LmsIdentityKind.API)

        found = await get_lms_user_mapping_by_lms_user_id_or_none(PLUGIN, LmsIdentityKind.LTI, LMS_USER_ID, session)

        assert found is None

    async def test_returns_the_active_mapping_beside_a_soft_deleted_one(
        self, user_id: int, session: AsyncSession
    ) -> None:
        deleted = await _create_mapping_row(user_id, session)
        deleted.soft_delete()
        await session.flush()
        active = await _create_mapping_row(user_id, session)

        found = await get_lms_user_mapping_by_lms_user_id_or_none(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, session)

        assert found is not None
        assert found.id == active.id


class TestGetLmsUserMappingByUserId:
    async def test_returns_the_mapping(self, user_id: int, session: AsyncSession) -> None:
        mapping = await _create_mapping_row(user_id, session)
        session.expunge_all()

        found = await get_lms_user_mapping_by_user_id_or_none(PLUGIN, LmsIdentityKind.API, user_id, session)

        assert found is not None
        assert found.id == mapping.id
        assert found.identity_kind == LmsIdentityKind.API

    async def test_returns_none_when_there_is_no_mapping(self, user_id: int, session: AsyncSession) -> None:
        found = await get_lms_user_mapping_by_user_id_or_none(PLUGIN, LmsIdentityKind.API, user_id, session)

        assert found is None

    async def test_returns_none_for_a_soft_deleted_mapping(self, user_id: int, session: AsyncSession) -> None:
        mapping = await _create_mapping_row(user_id, session)
        mapping.soft_delete()
        await session.flush()

        found = await get_lms_user_mapping_by_user_id_or_none(PLUGIN, LmsIdentityKind.API, user_id, session)

        assert found is None

    async def test_returns_none_when_the_user_is_soft_deleted(self, session: AsyncSession) -> None:
        user = await make_user(session, "ada")
        assert user.id is not None
        await _create_mapping_row(user.id, session)
        user.soft_delete()
        await session.flush()

        found = await get_lms_user_mapping_by_user_id_or_none(PLUGIN, LmsIdentityKind.API, user.id, session)

        assert found is None

    async def test_returns_none_when_the_user_no_longer_exists(self, session: AsyncSession) -> None:
        await _create_mapping_row(999999, session)

        found = await get_lms_user_mapping_by_user_id_or_none(PLUGIN, LmsIdentityKind.API, 999999, session)

        assert found is None

    async def test_returns_none_for_another_plugin(self, user_id: int, session: AsyncSession) -> None:
        await _create_mapping_row(user_id, session, plugin_name="openedx")

        found = await get_lms_user_mapping_by_user_id_or_none("canvas", LmsIdentityKind.API, user_id, session)

        assert found is None

    async def test_returns_none_for_another_identity_kind(self, user_id: int, session: AsyncSession) -> None:
        await _create_mapping_row(user_id, session, identity_kind=LmsIdentityKind.API)

        found = await get_lms_user_mapping_by_user_id_or_none(PLUGIN, LmsIdentityKind.LTI, user_id, session)

        assert found is None

    async def test_returns_the_active_mapping_beside_a_soft_deleted_one(
        self, user_id: int, session: AsyncSession
    ) -> None:
        deleted = await _create_mapping_row(user_id, session)
        deleted.soft_delete()
        await session.flush()
        active = await _create_mapping_row(user_id, session)

        found = await get_lms_user_mapping_by_user_id_or_none(PLUGIN, LmsIdentityKind.API, user_id, session)

        assert found is not None
        assert found.id == active.id


class TestCreateLmsUserMapping:
    async def test_stores_every_field(self, user_id: int, session: AsyncSession) -> None:
        created = await create_lms_user_mapping(
            PLUGIN,
            LmsIdentityKind.API,
            LMS_USER_ID,
            user_id,
            session,
            lms_username="ada-lms",
            lms_email="ada@lms.example",
            credentials={"access_token": "tok-123"},
        )
        mapping_id = created.id
        session.expunge_all()

        stored = await session.get(LmsUserMapping, mapping_id)

        assert stored is not None
        assert stored.plugin_name == PLUGIN
        assert stored.identity_kind == LmsIdentityKind.API
        assert stored.lms_user_id == LMS_USER_ID
        assert stored.user_id == user_id
        assert stored.lms_username == "ada-lms"
        assert stored.lms_email == "ada@lms.example"
        assert stored.credentials == {"access_token": "tok-123"}

    async def test_creates_an_api_mapping_without_credentials(self, user_id: int, session: AsyncSession) -> None:
        mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        assert mapping.id is not None
        assert mapping.credentials is None

    async def test_flushes_without_committing(self, user_id: int, session: AsyncSession) -> None:
        mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)
        assert mapping.id is not None

        await session.rollback()

        assert await _get_mappings(session) == []

    async def test_refuses_an_lms_user_another_user_holds(
        self, user_id: int, other_user_id: int, session: AsyncSession
    ) -> None:
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        with pytest.raises(LmsUserAlreadyMapped) as error:
            await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, other_user_id, session)

        assert error.value.plugin_name == PLUGIN
        assert error.value.identity_kind == LmsIdentityKind.API
        assert [row.user_id for row in await _get_mappings(session)] == [user_id]
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, "lms-other", other_user_id, session)

    async def test_refuses_a_user_who_already_holds_an_account(
        self, user_id: int, other_user_id: int, session: AsyncSession
    ) -> None:
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        with pytest.raises(UserAlreadyMappedToLms) as error:
            await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, "lms-other", user_id, session)

        assert error.value.user_id == user_id
        assert [row.lms_user_id for row in await _get_mappings(session)] == [LMS_USER_ID]
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, "lms-other", other_user_id, session)

    @pytest.mark.parametrize(
        ("plugin_name", "identity_kind", "is_deleted"),
        [
            (PLUGIN, LmsIdentityKind.API, True),
            (PLUGIN, LmsIdentityKind.LTI, False),
            ("canvas", LmsIdentityKind.API, False),
        ],
    )
    async def test_an_unrelated_mapping_of_the_lms_user_is_not_the_conflict(
        self,
        plugin_name: str,
        identity_kind: LmsIdentityKind,
        is_deleted: bool,
        user_id: int,
        other_user_id: int,
        session: AsyncSession,
    ) -> None:
        unrelated = await _create_mapping_row(
            other_user_id, session, plugin_name=plugin_name, identity_kind=identity_kind
        )
        if is_deleted:
            unrelated.soft_delete()
            await session.flush()
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, "lms-other", user_id, session)

        with pytest.raises(UserAlreadyMappedToLms):
            await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

    async def test_reports_the_lms_user_side_when_both_conflict(
        self, user_id: int, other_user_id: int, session: AsyncSession
    ) -> None:
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, "lms-1", user_id, session)
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, "lms-2", other_user_id, session)

        with pytest.raises(LmsUserAlreadyMapped):
            await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, "lms-1", other_user_id, session)

        assert len(await _get_mappings(session)) == 2

    async def test_refuses_the_same_pair_twice(self, user_id: int, session: AsyncSession) -> None:
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        with pytest.raises(LmsUserAlreadyMapped):
            await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        assert len(await _get_mappings(session)) == 1

    async def test_another_user_can_take_the_lms_user_of_a_soft_deleted_user(
        self, deleted_user_id: int, other_user_id: int, session: AsyncSession
    ) -> None:
        held = await _create_mapping_row(deleted_user_id, session)

        mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, other_user_id, session)

        by_lms_user_id = await get_lms_user_mapping_by_lms_user_id_or_none(
            PLUGIN, LmsIdentityKind.API, LMS_USER_ID, session
        )
        by_user_id = await get_lms_user_mapping_by_user_id_or_none(PLUGIN, LmsIdentityKind.API, other_user_id, session)
        assert mapping.id != held.id
        assert by_lms_user_id is not None and by_lms_user_id.id == mapping.id
        assert by_user_id is not None and by_user_id.id == mapping.id

    async def test_another_user_can_take_the_lms_user_of_a_user_who_no_longer_exists(
        self, other_user_id: int, session: AsyncSession
    ) -> None:
        held = await _create_mapping_row(999999, session)

        mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, other_user_id, session)

        assert mapping.user_id == other_user_id
        assert (await _get_reloaded_mapping(held.id, session)).is_deleted

    async def test_soft_deletes_the_deleted_users_mapping_and_clears_its_credentials(
        self, deleted_user_id: int, other_user_id: int, session: AsyncSession
    ) -> None:
        held = await create_lms_user_mapping(
            PLUGIN,
            LmsIdentityKind.API,
            LMS_USER_ID,
            deleted_user_id,
            session,
            lms_username=LMS_USERNAME,
            lms_email=LMS_EMAIL,
            credentials={"access_token": ACCESS_TOKEN},
        )

        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, other_user_id, session)

        stored = await _get_reloaded_mapping(held.id, session)
        assert stored.is_deleted
        assert stored.deleted_at is not None
        assert stored.credentials is None
        assert (stored.lms_username, stored.lms_email) == (LMS_USERNAME, LMS_EMAIL)

    async def test_taking_a_deleted_users_lms_user_logs_a_warning_without_lms_identity_or_credential(
        self, deleted_user_id: int, other_user_id: int, session: AsyncSession, caplog: pytest.LogCaptureFixture
    ) -> None:
        held = await create_lms_user_mapping(
            PLUGIN,
            LmsIdentityKind.API,
            LMS_USER_ID,
            deleted_user_id,
            session,
            lms_username="cy-lms",
            lms_email="cy@lms.example",
            credentials={"access_token": "tok-old"},
        )

        with caplog.at_level(logging.DEBUG, logger="sparkth.core.users.mappings"):
            await create_lms_user_mapping(
                PLUGIN,
                LmsIdentityKind.API,
                LMS_USER_ID,
                other_user_id,
                session,
                lms_username=LMS_USERNAME,
                lms_email=LMS_EMAIL,
                credentials={"access_token": ACCESS_TOKEN},
            )

        [record] = caplog.records
        assert record.levelname == "WARNING"
        assert f"[{held.id}]" in record.getMessage()
        for value in (LMS_USER_ID, "cy-lms", "cy@lms.example", "tok-old", LMS_USERNAME, LMS_EMAIL, ACCESS_TOKEN):
            assert value not in caplog.text

    @pytest.mark.parametrize(
        ("plugin_name", "identity_kind"), [("canvas", LmsIdentityKind.API), (PLUGIN, LmsIdentityKind.LTI)]
    )
    async def test_leaves_an_unrelated_mapping_of_the_deleted_user_untouched(
        self,
        plugin_name: str,
        identity_kind: LmsIdentityKind,
        deleted_user_id: int,
        other_user_id: int,
        session: AsyncSession,
    ) -> None:
        await _create_mapping_row(deleted_user_id, session)
        unrelated = await _create_mapping_row(
            deleted_user_id, session, plugin_name=plugin_name, identity_kind=identity_kind
        )

        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, other_user_id, session)

        assert not (await _get_reloaded_mapping(unrelated.id, session)).is_deleted

    async def test_soft_deletes_the_earlier_mapping_of_a_soft_deleted_user_on_their_own_create(
        self, deleted_user_id: int, session: AsyncSession
    ) -> None:
        earlier = await _create_mapping_row(deleted_user_id, session)

        mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, "lms-other", deleted_user_id, session)

        assert mapping.lms_user_id == "lms-other"
        assert not mapping.is_deleted
        assert (await _get_reloaded_mapping(earlier.id, session)).is_deleted

    async def test_a_refused_create_leaves_the_deleted_users_mapping_active(
        self, deleted_user_id: int, other_user_id: int, session: AsyncSession
    ) -> None:
        held = await create_lms_user_mapping(
            PLUGIN,
            LmsIdentityKind.API,
            LMS_USER_ID,
            deleted_user_id,
            session,
            credentials={"access_token": ACCESS_TOKEN},
        )
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, "lms-other", other_user_id, session)

        with pytest.raises(UserAlreadyMappedToLms):
            await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, other_user_id, session)

        stored = await _get_reloaded_mapping(held.id, session)
        assert not stored.is_deleted
        assert stored.credentials == {"access_token": ACCESS_TOKEN}

    async def test_refuses_when_the_retry_conflicts_again(
        self, deleted_user_id: int, other_user_id: int, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await _create_mapping_row(deleted_user_id, session)
        soft_delete = AsyncMock()
        monkeypatch.setattr("sparkth.core.users.mappings.soft_delete_lms_user_mapping", soft_delete)

        with pytest.raises(LmsUserAlreadyMapped):
            await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, other_user_id, session)

        assert soft_delete.await_count == 1
        assert len(await _get_mappings(session)) == 1

    @pytest.mark.parametrize("credentials", [{"access_token": "t"}, {}])
    async def test_rejects_credentials_on_an_lti_mapping(
        self, user_id: int, credentials: dict[str, Any], session: AsyncSession
    ) -> None:
        with pytest.raises(ValueError):
            await create_lms_user_mapping(
                PLUGIN, LmsIdentityKind.LTI, LMS_USER_ID, user_id, session, credentials=credentials
            )

        assert await _get_mappings(session) == []

    async def test_reraises_an_integrity_error_that_is_not_a_conflict(
        self, session: AsyncSession, audit_events: AuditEventsFetcher, caplog: pytest.LogCaptureFixture
    ) -> None:
        with pytest.raises(IntegrityError):
            await create_lms_user_mapping(
                PLUGIN,
                LmsIdentityKind.API,
                LMS_USER_ID,
                cast(int, None),
                session,
                lms_username=LMS_USERNAME,
                lms_email=LMS_EMAIL,
                credentials={"access_token": ACCESS_TOKEN},
            )

        for value in (LMS_USER_ID, LMS_USERNAME, LMS_EMAIL, ACCESS_TOKEN):
            assert value not in caplog.text
        assert [record.levelname for record in caplog.records] == ["ERROR"]
        await session.rollback()
        assert await audit_events() == []

    @pytest.mark.parametrize(("same_user", "lms_user_id", "exception", "error_detail"), CONFLICT_SIDES)
    async def test_a_refused_create_leaks_no_lms_identity_or_credential(
        self,
        user_id: int,
        other_user_id: int,
        same_user: bool,
        lms_user_id: str,
        exception: type[Exception],
        error_detail: str,
        session: AsyncSession,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        with caplog.at_level(logging.DEBUG, logger="sparkth.core.users.mappings"):
            with pytest.raises(exception) as error:
                await create_lms_user_mapping(
                    PLUGIN,
                    LmsIdentityKind.API,
                    lms_user_id,
                    user_id if same_user else other_user_id,
                    session,
                    lms_username=LMS_USERNAME,
                    lms_email=LMS_EMAIL,
                    credentials={"access_token": ACCESS_TOKEN},
                )

        reported = "".join(traceback.format_exception(error.value))
        for value in (LMS_USER_ID, lms_user_id, LMS_USERNAME, LMS_EMAIL, ACCESS_TOKEN):
            assert value not in str(error.value)
            assert value not in reported
            assert value not in caplog.text
        assert [record.levelname for record in caplog.records] == ["WARNING"]


class TestCreateLmsUserMappingAudit:
    async def test_records_the_created_event(
        self, user_id: int, session: AsyncSession, audit_events: AuditEventsFetcher
    ) -> None:
        with audit_context(AuditSystemContext(actor=UserActor(id="42", label="ada"))):
            mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        [event] = await audit_events()
        assert (event.category, event.action) == ("lms_user_mapping", "created")
        assert event.outcome == "success"
        assert (event.actor_type, event.actor_id) == ("user", "42")
        assert (event.target_type, event.target_id) == ("user", str(user_id))
        assert event.old_values is None
        assert event.new_values == {"lms_user_mapping_id": mapping.id, "plugin_name": PLUGIN, "identity_kind": "api"}

    async def test_the_created_event_seals_no_lms_identity(
        self, user_id: int, session: AsyncSession, audit_events: AuditEventsFetcher
    ) -> None:
        await create_lms_user_mapping(
            PLUGIN,
            LmsIdentityKind.API,
            LMS_USER_ID,
            user_id,
            session,
            lms_username="ada-lms",
            lms_email="ada@lms.example",
            credentials={"access_token": "tok-123"},
        )

        [event] = await audit_events()
        sealed = event.canonical_bytes.decode()
        for value in (LMS_USER_ID, "ada-lms", "ada@lms.example", "tok-123"):
            assert value not in sealed

    async def test_rollback_discards_the_mapping_and_its_record(
        self, user_id: int, session: AsyncSession, audit_events: AuditEventsFetcher
    ) -> None:
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        await session.rollback()

        assert await audit_events() == []
        assert await _get_mappings(session) == []

    async def test_records_the_deleted_event_then_the_created_event(
        self, deleted_user_id: int, other_user_id: int, session: AsyncSession, audit_events: AuditEventsFetcher
    ) -> None:
        held = await _create_mapping_row(deleted_user_id, session)

        with audit_context(AuditSystemContext(actor=UserActor(id="42", label="bo"))):
            mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, other_user_id, session)

        deleted, created = await audit_events()
        assert (deleted.category, deleted.action, deleted.outcome) == ("lms_user_mapping", "deleted", "success")
        assert (deleted.actor_type, deleted.actor_id) == ("user", "42")
        assert (deleted.target_type, deleted.target_id) == ("user", str(deleted_user_id))
        assert deleted.old_values == {"lms_user_mapping_id": held.id, "plugin_name": PLUGIN, "identity_kind": "api"}
        assert (created.action, created.outcome) == ("created", "success")
        assert (created.target_type, created.target_id) == ("user", str(other_user_id))
        assert created.new_values == {"lms_user_mapping_id": mapping.id, "plugin_name": PLUGIN, "identity_kind": "api"}

    async def test_taking_a_deleted_users_lms_user_seals_no_lms_identity_or_credential(
        self, deleted_user_id: int, other_user_id: int, session: AsyncSession, audit_events: AuditEventsFetcher
    ) -> None:
        await create_lms_user_mapping(
            PLUGIN,
            LmsIdentityKind.API,
            LMS_USER_ID,
            deleted_user_id,
            session,
            lms_username="cy-lms",
            lms_email="cy@lms.example",
            credentials={"access_token": "tok-old"},
        )

        await create_lms_user_mapping(
            PLUGIN,
            LmsIdentityKind.API,
            LMS_USER_ID,
            other_user_id,
            session,
            lms_username=LMS_USERNAME,
            lms_email=LMS_EMAIL,
            credentials={"access_token": ACCESS_TOKEN},
        )

        events = await audit_events()
        assert [event.action for event in events] == ["created", "deleted", "created"]
        for event in events:
            sealed = event.canonical_bytes.decode()
            for value in (LMS_USER_ID, "cy-lms", "cy@lms.example", "tok-old", LMS_USERNAME, LMS_EMAIL, ACCESS_TOKEN):
                assert value not in sealed

    async def test_rollback_discards_the_soft_delete_of_the_deleted_users_mapping(
        self, deleted_user_id: int, other_user_id: int, session: AsyncSession, audit_events: AuditEventsFetcher
    ) -> None:
        held = await create_lms_user_mapping(
            PLUGIN,
            LmsIdentityKind.API,
            LMS_USER_ID,
            deleted_user_id,
            session,
            credentials={"access_token": ACCESS_TOKEN},
        )
        held_id = held.id
        await session.commit()
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, other_user_id, session)

        await session.rollback()

        assert [event.action for event in await audit_events()] == ["created"]
        assert [row.id for row in await _get_mappings(session)] == [held_id]
        stored = await _get_reloaded_mapping(held_id, session)
        assert not stored.is_deleted
        assert stored.credentials == {"access_token": ACCESS_TOKEN}

    @pytest.mark.parametrize(("same_user", "lms_user_id", "exception", "error_detail"), CONFLICT_SIDES)
    async def test_a_refused_retry_keeps_the_deleted_users_mapping_and_records_only_the_refusal(
        self,
        deleted_user_id: int,
        user_id: int,
        other_user_id: int,
        same_user: bool,
        lms_user_id: str,
        exception: type[Exception],
        error_detail: str,
        session: AsyncSession,
        audit_events: AuditEventsFetcher,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        held = await create_lms_user_mapping(
            PLUGIN,
            LmsIdentityKind.API,
            LMS_USER_ID,
            deleted_user_id,
            session,
            credentials={"access_token": ACCESS_TOKEN},
        )
        held_id = held.id
        await session.commit()
        # The real soft-delete runs, then a competing row takes a key before the retry.
        monkeypatch.setattr(
            "sparkth.core.users.mappings.soft_delete_lms_user_mapping",
            partial(_soft_delete_then_create_competing_row, other_user_id if same_user else user_id, lms_user_id),
        )

        with pytest.raises(exception) as error:
            await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, other_user_id, session)
        await session.commit()

        assert error.value.__context__ is None
        events = await audit_events()
        assert [(event.action, event.outcome) for event in events] == [("created", "success"), ("created", "denied")]
        assert events[-1].error_detail == error_detail
        stored = await _get_reloaded_mapping(held_id, session)
        assert not stored.is_deleted
        assert stored.credentials == {"access_token": ACCESS_TOKEN}

    async def test_create_fails_when_the_record_fails(
        self, user_id: int, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("sparkth.core.users.mappings.record_event", AsyncMock(side_effect=SQLAlchemyError))

        with pytest.raises(SQLAlchemyError):
            await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        await session.rollback()
        assert await _get_mappings(session) == []

    @pytest.mark.parametrize(("same_user", "lms_user_id", "exception", "error_detail"), CONFLICT_SIDES)
    async def test_a_refused_create_leaves_a_denied_event(
        self,
        user_id: int,
        other_user_id: int,
        same_user: bool,
        lms_user_id: str,
        exception: type[Exception],
        error_detail: str,
        session: AsyncSession,
        audit_events: AuditEventsFetcher,
    ) -> None:
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)
        target_user_id = user_id if same_user else other_user_id

        with pytest.raises(exception):
            await create_lms_user_mapping(
                PLUGIN,
                LmsIdentityKind.API,
                lms_user_id,
                target_user_id,
                session,
                lms_username=LMS_USERNAME,
                lms_email=LMS_EMAIL,
            )
        await session.rollback()

        event = (await audit_events())[-1]
        assert (event.action, event.outcome) == ("created", "denied")
        assert event.target_id == str(target_user_id)
        assert event.error_detail == error_detail
        assert event.new_values == {"plugin_name": PLUGIN, "identity_kind": "api"}
        for value in (LMS_USER_ID, lms_user_id, LMS_USERNAME, LMS_EMAIL):
            assert value not in event.canonical_bytes.decode()

    async def test_a_refused_create_fails_when_the_record_fails(
        self, user_id: int, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)
        monkeypatch.setattr("sparkth.core.users.mappings.record_event_now", AsyncMock(side_effect=SQLAlchemyError))

        with pytest.raises(SQLAlchemyError) as error:
            await create_lms_user_mapping(
                PLUGIN,
                LmsIdentityKind.API,
                LMS_USER_ID,
                user_id,
                session,
                lms_username=LMS_USERNAME,
                lms_email=LMS_EMAIL,
            )

        reported = "".join(traceback.format_exception(error.value))
        for value in (LMS_USER_ID, LMS_USERNAME, LMS_EMAIL):
            assert value not in reported


async def _get_reloaded_mapping(mapping_id: int | None, session: AsyncSession) -> LmsUserMapping:
    session.expunge_all()
    mapping = await session.get(LmsUserMapping, mapping_id)
    assert mapping is not None
    return mapping


class TestSoftDeleteLmsUserMapping:
    async def test_marks_the_mapping_deleted_and_clears_its_credentials(
        self, user_id: int, session: AsyncSession
    ) -> None:
        mapping = await create_lms_user_mapping(
            PLUGIN,
            LmsIdentityKind.API,
            LMS_USER_ID,
            user_id,
            session,
            lms_username="ada-lms",
            lms_email="ada@lms.example",
            credentials={"access_token": "tok-123"},
        )

        await soft_delete_lms_user_mapping(mapping, session)

        stored = await _get_reloaded_mapping(mapping.id, session)
        assert stored.is_deleted
        assert stored.deleted_at is not None
        assert stored.credentials is None
        assert (stored.lms_username, stored.lms_email) == ("ada-lms", "ada@lms.example")

    async def test_the_user_can_then_connect_a_different_lms_user(self, user_id: int, session: AsyncSession) -> None:
        await soft_delete_lms_user_mapping(
            await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session), session
        )

        mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, "lms-other", user_id, session)

        assert mapping.lms_user_id == "lms-other"

    async def test_another_user_can_then_take_the_lms_user(
        self, user_id: int, other_user_id: int, session: AsyncSession
    ) -> None:
        await soft_delete_lms_user_mapping(
            await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session), session
        )

        mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, other_user_id, session)

        assert mapping.user_id == other_user_id

    async def test_the_same_pair_can_be_connected_again(self, user_id: int, session: AsyncSession) -> None:
        deleted = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)
        await soft_delete_lms_user_mapping(deleted, session)

        mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        by_lms_user_id = await get_lms_user_mapping_by_lms_user_id_or_none(
            PLUGIN, LmsIdentityKind.API, LMS_USER_ID, session
        )
        by_user_id = await get_lms_user_mapping_by_user_id_or_none(PLUGIN, LmsIdentityKind.API, user_id, session)
        assert mapping.id != deleted.id
        assert by_lms_user_id is not None and by_lms_user_id.id == mapping.id
        assert by_user_id is not None and by_user_id.id == mapping.id

    async def test_leaves_the_users_lti_mapping_untouched(self, user_id: int, session: AsyncSession) -> None:
        lti = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.LTI, LMS_USER_ID, user_id, session)
        api = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        await soft_delete_lms_user_mapping(api, session)

        found = await get_lms_user_mapping_by_lms_user_id_or_none(PLUGIN, LmsIdentityKind.LTI, LMS_USER_ID, session)
        assert found is not None
        assert found.id == lti.id
        assert not found.is_deleted

    async def test_deleting_twice_records_nothing_more(
        self, user_id: int, session: AsyncSession, audit_events: AuditEventsFetcher
    ) -> None:
        mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)
        await soft_delete_lms_user_mapping(mapping, session)
        deleted_at = mapping.deleted_at

        await soft_delete_lms_user_mapping(mapping, session)

        assert mapping.deleted_at == deleted_at
        assert [event.action for event in await audit_events()].count("deleted") == 1

    async def test_records_the_deleted_event(
        self, user_id: int, session: AsyncSession, audit_events: AuditEventsFetcher
    ) -> None:
        mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)

        await soft_delete_lms_user_mapping(mapping, session)

        event = (await audit_events())[-1]
        assert (event.category, event.action) == ("lms_user_mapping", "deleted")
        assert event.outcome == "success"
        assert (event.target_type, event.target_id) == ("user", str(user_id))
        assert event.new_values is None
        assert event.old_values == {"lms_user_mapping_id": mapping.id, "plugin_name": PLUGIN, "identity_kind": "api"}

    async def test_the_deleted_event_seals_no_lms_identity(
        self, user_id: int, session: AsyncSession, audit_events: AuditEventsFetcher
    ) -> None:
        mapping = await create_lms_user_mapping(
            PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session, credentials={"access_token": "tok-123"}
        )

        await soft_delete_lms_user_mapping(mapping, session)

        event = (await audit_events())[-1]
        assert event.action == "deleted"
        sealed = event.canonical_bytes.decode()
        assert LMS_USER_ID not in sealed
        assert "tok-123" not in sealed

    async def test_rollback_discards_the_deletion_and_its_record(
        self, user_id: int, session: AsyncSession, audit_events: AuditEventsFetcher
    ) -> None:
        mapping = await create_lms_user_mapping(
            PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session, credentials={"access_token": "tok-123"}
        )
        mapping_id = mapping.id
        await session.commit()
        await soft_delete_lms_user_mapping(mapping, session)

        await session.rollback()

        assert "deleted" not in [event.action for event in await audit_events()]
        stored = await _get_reloaded_mapping(mapping_id, session)
        assert not stored.is_deleted
        assert stored.credentials == {"access_token": "tok-123"}

    async def test_delete_fails_when_the_record_fails(
        self, user_id: int, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mapping = await create_lms_user_mapping(PLUGIN, LmsIdentityKind.API, LMS_USER_ID, user_id, session)
        mapping_id = mapping.id
        await session.commit()
        monkeypatch.setattr("sparkth.core.users.mappings.record_event", AsyncMock(side_effect=SQLAlchemyError))

        with pytest.raises(SQLAlchemyError):
            await soft_delete_lms_user_mapping(mapping, session)

        await session.rollback()
        assert not (await _get_reloaded_mapping(mapping_id, session)).is_deleted
