"""Tests for LLMConfigService."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from sparkth.core.models.llm import LLMConfig
from sparkth.core.models.user import User
from sparkth.llm.exceptions import LLMServiceConfigUnavailableError
from sparkth.llm.service import LLMConfigService

if TYPE_CHECKING:
    from sqlmodel.ext.asyncio.session import AsyncSession


def _make_service() -> tuple[LLMConfigService, MagicMock, MagicMock]:
    enc = MagicMock()
    enc.encrypt.return_value = "enc-secret"
    enc.decrypt.return_value = "sk-plaintext"
    enc.mask_key.return_value = "sk-...abcd"
    cache = MagicMock()
    cache.make_key.return_value = "cache-key"
    cache.get = AsyncMock(return_value=None)
    cache.set = AsyncMock()
    cache.delete = AsyncMock()
    return LLMConfigService(encryption=enc, cache=cache), enc, cache


def _make_session(result: LLMConfig | None = None) -> AsyncMock:
    session = AsyncMock()
    mock_result = MagicMock()
    mock_result.first.return_value = result
    mock_result.one_or_none.return_value = result
    mock_result.all.return_value = [result] if result else []
    session.exec.return_value = mock_result
    session.add = MagicMock()
    return session


@pytest.mark.asyncio
async def test_create_stores_encrypted_key() -> None:
    service, enc, _ = _make_service()
    session = AsyncMock()
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
    session.add = MagicMock()

    no_conflict = MagicMock()
    no_conflict.first.return_value = None
    session.exec = AsyncMock(return_value=no_conflict)

    await service.create(
        session=session,
        user_id=1,
        name="My Key",
        provider="anthropic",
        model="claude-sonnet-4-20250514",
        api_key="sk-real",
    )

    enc.encrypt.assert_called_once_with("sk-real")
    # The config row is added first; the llm_config.created audit row follows.
    added = session.add.call_args_list[0][0][0]
    assert added.encrypted_key == "enc-secret"
    assert added.user_id == 1
    assert added.name == "My Key"


@pytest.mark.asyncio
async def test_create_duplicate_name_via_pre_check_raises() -> None:
    service, _, _ = _make_service()
    existing = LLMConfig(
        id=7,
        user_id=1,
        name="My Key",
        provider="openai",
        model="gpt-4o",
        encrypted_key="enc",
        masked_key="sk-...abcd",
    )
    session = _make_session(existing)

    with pytest.raises(ValueError, match="already exists"):
        await service.create(
            session=session,
            user_id=1,
            name="My Key",
            provider="anthropic",
            model="claude-sonnet-4-20250514",
            api_key="sk-real",
        )


@pytest.mark.asyncio
async def test_create_duplicate_name_integrity_fallback_raises() -> None:
    from sqlalchemy.exc import IntegrityError

    service, _, _ = _make_service()
    session = AsyncMock()

    # Pre-check returns no conflict; race condition causes IntegrityError at flush
    no_conflict = MagicMock()
    no_conflict.first.return_value = None
    session.exec = AsyncMock(return_value=no_conflict)
    session.flush = AsyncMock(side_effect=IntegrityError("", {}, Exception()))
    session.add = MagicMock()

    with pytest.raises(ValueError, match="already exists"):
        await service.create(
            session=session,
            user_id=1,
            name="My Key",
            provider="anthropic",
            model="claude-sonnet-4-20250514",
            api_key="sk-real",
        )


@pytest.mark.asyncio
async def test_list_returns_user_configs() -> None:
    service, _, _ = _make_service()
    config = LLMConfig(
        user_id=1, name="K", provider="openai", model="gpt-4o", encrypted_key="enc", masked_key="sk-...abcd"
    )
    session = _make_session(config)

    results = await service.list(session=session, user_id=1)

    assert results == [config]


@pytest.mark.asyncio
async def test_resolve_returns_decrypted_key_and_updates_last_used() -> None:
    service, enc, cache = _make_service()
    config = LLMConfig(
        id=5, user_id=1, name="K", provider="openai", model="gpt-4o", encrypted_key="enc-abc", masked_key="sk-...abcd"
    )
    session = _make_session(config)

    returned_config, api_key = await service.resolve(session=session, user_id=1, config_id=5)

    assert api_key == "sk-plaintext"
    assert returned_config is config
    enc.decrypt.assert_called_once_with("enc-abc")
    cache.set.assert_awaited_once()


@pytest.mark.asyncio
async def test_resolve_cache_hit_skips_encryption_of_stored_key() -> None:
    service, enc, cache = _make_service()
    cache.get = AsyncMock(return_value="enc-cached")
    config = LLMConfig(
        id=5, user_id=1, name="K", provider="openai", model="gpt-4o", encrypted_key="enc-abc", masked_key="sk-...abcd"
    )
    session = _make_session(config)

    returned_config, api_key = await service.resolve(session=session, user_id=1, config_id=5)

    assert api_key == "sk-plaintext"
    assert returned_config is config
    enc.decrypt.assert_called_once_with("enc-cached")
    cache.set.assert_not_awaited()


@pytest.mark.asyncio
async def test_resolve_unknown_config_raises() -> None:
    service, _, _ = _make_service()
    session = _make_session(None)

    with pytest.raises(ValueError, match="LLMConfig 99 not found"):
        await service.resolve(session=session, user_id=1, config_id=99)


@pytest.mark.asyncio
async def test_resolve_empty_model_raises() -> None:
    service, _, _ = _make_service()
    config = LLMConfig(
        id=5, user_id=1, name="K", provider="openai", model="", encrypted_key="enc-abc", masked_key="sk-...abcd"
    )
    session = _make_session(config)

    with pytest.raises(ValueError, match="has no model set"):
        await service.resolve(session=session, user_id=1, config_id=5)


@pytest.mark.asyncio
async def test_delete_soft_deletes_and_returns_true() -> None:
    service, _, _ = _make_service()
    config = LLMConfig(
        id=5, user_id=1, name="K", provider="openai", model="gpt-4o", encrypted_key="enc", masked_key="sk-...abcd"
    )
    session = _make_session(config)

    result = await service.delete(session=session, user_id=1, config_id=5)

    assert result is True
    assert config.deleted_at is not None


@pytest.mark.asyncio
async def test_delete_not_found_returns_false() -> None:
    service, _, _ = _make_service()
    session = _make_session(None)

    result = await service.delete(session=session, user_id=1, config_id=99)

    assert result is False


@pytest.mark.asyncio
async def test_update_name_and_model() -> None:
    service, _, _ = _make_service()
    config = LLMConfig(
        id=5, user_id=1, name="Old", provider="openai", model="gpt-4o", encrypted_key="enc", masked_key="sk-...abcd"
    )
    session = AsyncMock()
    session.add = MagicMock()

    get_result = MagicMock()
    get_result.first.return_value = config
    no_conflict = MagicMock()
    no_conflict.first.return_value = None
    session.exec.side_effect = [get_result, no_conflict]

    result = await service.update(session=session, user_id=1, config_id=5, name="New", model="gpt-4o-mini")

    assert result.name == "New"
    assert result.model == "gpt-4o-mini"
    session.add.assert_called()


@pytest.mark.asyncio
async def test_update_name_only_leaves_model_unchanged() -> None:
    service, _, _ = _make_service()
    config = LLMConfig(
        id=5, user_id=1, name="Old", provider="openai", model="gpt-4o", encrypted_key="enc", masked_key="sk-...abcd"
    )
    session = AsyncMock()
    session.add = MagicMock()

    get_result = MagicMock()
    get_result.first.return_value = config
    no_conflict = MagicMock()
    no_conflict.first.return_value = None
    session.exec.side_effect = [get_result, no_conflict]

    result = await service.update(session=session, user_id=1, config_id=5, name="New")

    assert result.name == "New"
    assert result.model == "gpt-4o"


@pytest.mark.asyncio
async def test_update_invalid_model_raises_validation_error() -> None:
    from sparkth.llm.exceptions import LLMConfigValidationError

    service, _, _ = _make_service()
    config = LLMConfig(
        id=5, user_id=1, name="Old", provider="openai", model="gpt-4o", encrypted_key="enc", masked_key="sk-...abcd"
    )
    session = _make_session(config)
    with pytest.raises(LLMConfigValidationError, match="not available for provider 'openai'"):
        await service.update(session=session, user_id=1, config_id=5, model="claude-sonnet-4-20250514")


@pytest.mark.asyncio
async def test_update_not_found_raises() -> None:
    service, _, _ = _make_service()
    session = _make_session(None)

    with pytest.raises(ValueError, match="LLMConfig 99 not found"):
        await service.update(session=session, user_id=1, config_id=99, name="X")


@pytest.mark.asyncio
async def test_update_duplicate_name_via_pre_check_raises() -> None:
    service, _, _ = _make_service()
    config = LLMConfig(
        id=5, user_id=1, name="Old", provider="openai", model="gpt-4o", encrypted_key="enc", masked_key="sk-...abcd"
    )
    conflicting = LLMConfig(
        id=7, user_id=1, name="Taken", provider="openai", model="gpt-4o", encrypted_key="enc", masked_key="sk-...abcd"
    )

    session = AsyncMock()
    session.add = MagicMock()

    get_result = MagicMock()
    get_result.first.return_value = config
    conflict_result = MagicMock()
    conflict_result.first.return_value = conflicting
    session.exec.side_effect = [get_result, conflict_result]

    with pytest.raises(ValueError, match="already exists"):
        await service.update(session=session, user_id=1, config_id=5, name="Taken")


@pytest.mark.asyncio
async def test_update_duplicate_name_raises() -> None:
    from sqlalchemy.exc import IntegrityError

    service, _, _ = _make_service()
    config = LLMConfig(
        id=5, user_id=1, name="Old", provider="openai", model="gpt-4o", encrypted_key="enc", masked_key="sk-...abcd"
    )

    session = AsyncMock()
    session.add = MagicMock()

    # Pre-check returns no conflict; race condition causes IntegrityError at flush
    get_result = MagicMock()
    get_result.first.return_value = config
    no_conflict = MagicMock()
    no_conflict.first.return_value = None
    session.exec.side_effect = [get_result, no_conflict]
    session.flush = AsyncMock(side_effect=IntegrityError("", {}, Exception()))

    with pytest.raises(ValueError, match="name.*already exists"):
        await service.update(session=session, user_id=1, config_id=5, name="Taken")


@pytest.mark.asyncio
async def test_rotate_key_updates_encrypted_and_masked() -> None:
    service, enc, _ = _make_service()
    config = LLMConfig(
        id=5, user_id=1, name="K", provider="openai", model="gpt-4o", encrypted_key="old-enc", masked_key="old-mask"
    )
    session = _make_session(config)

    result = await service.rotate_key(session=session, user_id=1, config_id=5, api_key="sk-new")

    enc.encrypt.assert_called_once_with("sk-new")
    assert result.encrypted_key == "enc-secret"
    assert result.masked_key == "sk-****-new"


@pytest.mark.asyncio
async def test_rotate_key_evicts_cache() -> None:
    service, _, cache = _make_service()
    config = LLMConfig(
        id=5, user_id=1, name="K", provider="openai", model="gpt-4o", encrypted_key="old-enc", masked_key="old-mask"
    )
    session = _make_session(config)

    await service.rotate_key(session=session, user_id=1, config_id=5, api_key="sk-new")

    cache.delete.assert_awaited_once_with("cache-key")


@pytest.mark.asyncio
async def test_rotate_key_not_found_raises() -> None:
    service, _, _ = _make_service()
    session = _make_session(None)

    with pytest.raises(ValueError, match="LLMConfig 99 not found"):
        await service.rotate_key(session=session, user_id=1, config_id=99, api_key="sk-new")


@pytest.mark.asyncio
async def test_set_active_deactivates_config() -> None:
    service, _, _ = _make_service()
    config = LLMConfig(
        id=5,
        user_id=1,
        name="K",
        provider="openai",
        model="gpt-4o",
        encrypted_key="enc",
        masked_key="sk-...abcd",
        is_active=True,
    )
    session = _make_session(config)

    result = await service.set_active(session=session, user_id=1, config_id=5, is_active=False)

    assert result.is_active is False
    session.add.assert_called()


@pytest.mark.asyncio
async def test_set_active_activates_config() -> None:
    service, _, _ = _make_service()
    config = LLMConfig(
        id=5,
        user_id=1,
        name="K",
        provider="openai",
        model="gpt-4o",
        encrypted_key="enc",
        masked_key="sk-...abcd",
        is_active=False,
    )
    # set_active bypasses the is_active filter — fetch directly
    session = _make_session(config)

    result = await service.set_active(session=session, user_id=1, config_id=5, is_active=True)

    assert result.is_active is True


@pytest.mark.asyncio
async def test_set_active_not_found_raises() -> None:
    service, _, _ = _make_service()
    session = _make_session(None)

    with pytest.raises(ValueError, match="LLMConfig 99 not found"):
        await service.set_active(session=session, user_id=1, config_id=99, is_active=False)


@pytest.mark.asyncio
async def test_assert_name_available_filters_out_deleted_rows() -> None:
    """WHERE clause must include is_deleted = false so deleted names remain reusable."""
    service, _, _ = _make_service()
    session = AsyncMock()
    no_result = MagicMock()
    no_result.first.return_value = None
    session.exec = AsyncMock(return_value=no_result)

    await service._assert_name_available(session, user_id=1, name="my-key")

    stmt = session.exec.call_args[0][0]
    assert "is_deleted" in str(stmt.whereclause).lower()


@pytest.mark.asyncio
async def test_name_reuse_after_soft_delete(session: "AsyncSession") -> None:
    """After soft-deleting a config, the same name must be accepted for a new one."""

    service, _, _ = _make_service()

    deleted = LLMConfig(
        user_id=99,
        name="reusable",
        provider="openai",
        model="gpt-4o",
        encrypted_key="enc",
        masked_key="sk-...abcd",
    )
    deleted.soft_delete()
    session.add(deleted)
    await session.flush()

    # Must not raise — the deleted row should be invisible to the name check
    await service._assert_name_available(session, user_id=99, name="reusable")


async def _seed_service_config(session: "AsyncSession", **changes: Any) -> LLMConfig:
    """A key held by a service account, user 7, committed."""
    fields: dict[str, Any] = {
        "user_id": 7,
        "name": "Site key",
        "provider": "openai",
        "model": "gpt-4o",
        "encrypted_key": "enc-abc",
        "masked_key": "sk-...abcd",
        **changes,
    }
    session.add(User(id=7, name="Site", username="site-service", email="site@example.com"))
    config = LLMConfig(**fields)
    session.add(config)
    await session.commit()
    await session.refresh(config)
    return config


async def test_a_service_accounts_key_is_resolved_for_someone_else(session: "AsyncSession") -> None:
    service, _, _ = _make_service()
    config = await _seed_service_config(session)
    assert config.id is not None

    resolved, api_key = await service.resolve_service_config(session, 7, config.id)

    assert (resolved.id, api_key) == (config.id, "sk-plaintext")


@pytest.mark.parametrize(
    ("changes", "owner_id"),
    [({}, 8), ({"is_active": False}, 7), ({"model": ""}, 7), ({"is_deleted": True}, 7)],
    ids=["held-by-another-account", "deactivated", "no-model", "deleted"],
)
async def test_a_service_key_that_cannot_be_used_is_one_error_that_names_no_account(
    session: "AsyncSession", changes: dict[str, Any], owner_id: int
) -> None:
    service, _, _ = _make_service()
    config = await _seed_service_config(session, **changes)
    assert config.id is not None

    with pytest.raises(LLMServiceConfigUnavailableError) as raised:
        await service.resolve_service_config(session, owner_id, config.id)

    assert str(owner_id) not in str(raised.value)
