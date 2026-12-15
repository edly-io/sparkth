"""LLMConfigService — CRUD and key resolution for LLMConfig."""

from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.llm import LLMConfig
from sparkth.lib.audit import record_event
from sparkth.lib.audit.events import (
    AuditChange,
    AuditOutcome,
    AuditTarget,
    LLMConfigCreatedAuditEvent,
    LLMConfigDeletedAuditEvent,
    LLMConfigKeyReadAuditEvent,
    LLMConfigKeyRotatedAuditEvent,
    LLMConfigUpdatedAuditEvent,
)
from sparkth.lib.encryption import mask_secret
from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.llm.exceptions import (
    LLMConfigDuplicateNameError,
    LLMConfigInactiveError,
    LLMConfigModelNotSetError,
    LLMConfigNotFoundError,
    LLMConfigValidationError,
    LLMServiceConfigUnavailableError,
)
from sparkth.llm.protocols import SupportsCache, SupportsEncryption
from sparkth.llm.providers import get_models_for_provider

logger = get_logger(__name__)

_CACHE_PREFIX = "llm_config"


def _create_identity_audit_snapshot(config: LLMConfig) -> dict[str, str]:
    """The non-secret description of a config used in create/delete snapshots."""
    return {"name": config.name, "provider": config.provider, "model": config.model}


def _create_mutable_audit_snapshot(config: LLMConfig) -> dict[str, str | bool]:
    """The fields ``update``/``set_active`` may change, for before/after snapshots."""
    return {"name": config.name, "model": config.model, "is_active": config.is_active}


def _create_key_audit_snapshot(masked_key: str) -> dict[str, str]:
    """The masked form of a config's key, for key-rotation snapshots."""
    return {"masked_key": masked_key}


def _target(config: LLMConfig) -> AuditTarget:
    """The audit target every ``llm_config.*`` event points at.

    Snapshots never include ``encrypted_key``; key rotation records the masked keys.
    """
    return AuditTarget(type="llm_config", id=str(config.id))


class LLMConfigService:
    def __init__(self, encryption: SupportsEncryption, cache: SupportsCache) -> None:
        """Initialize with encryption and cache services."""
        self.encryption = encryption
        self.cache = cache

    async def _assert_name_available(
        self, session: AsyncSession, user_id: int, name: str, exclude_id: int | None = None
    ) -> None:
        """Raise LLMConfigDuplicateNameError if name is already taken by a non-deleted config for this user."""
        clauses = [col(LLMConfig.user_id) == user_id, col(LLMConfig.name) == name, col(LLMConfig.is_deleted) == False]  # noqa: E712
        if exclude_id is not None:
            clauses.append(col(LLMConfig.id) != exclude_id)
        dup = await session.exec(select(LLMConfig).where(*clauses))
        if dup.first() is not None:
            raise LLMConfigDuplicateNameError(name)

    async def create(
        self,
        session: AsyncSession,
        user_id: int,
        name: str,
        provider: str,
        model: str,
        api_key: str,
    ) -> LLMConfig:
        """Create a new LLM config, encrypting the API key. Raises LLMConfigDuplicateNameError on duplicate name."""
        await self._assert_name_available(session, user_id, name)
        config = LLMConfig(
            user_id=user_id,
            name=name,
            provider=provider.lower(),
            model=model,
            encrypted_key=self.encryption.encrypt(api_key),
            masked_key=mask_secret(api_key),
        )
        session.add(config)
        try:
            await session.flush()
        except IntegrityError as exc:
            raise LLMConfigDuplicateNameError(name) from exc
        await session.refresh(config)
        await record_event(
            session,
            LLMConfigCreatedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=_target(config),
                change=AuditChange(new=_create_identity_audit_snapshot(config)),
            ),
        )
        logger.info("Created LLMConfig id=%s for user_id=%s provider=%s", config.id, user_id, provider)
        return config

    async def list(self, session: AsyncSession, user_id: int, include_inactive: bool = False) -> list[LLMConfig]:
        """Return all non-deleted LLM configs for a user, newest first.

        By default only active configs are returned. Pass include_inactive=True
        to also include deactivated configs (e.g. for the settings page).
        """
        clauses = [
            col(LLMConfig.user_id) == user_id,
            col(LLMConfig.is_deleted) == False,  # noqa: E712
        ]
        if not include_inactive:
            clauses.append(col(LLMConfig.is_active) == True)  # noqa: E712
        result = await session.exec(select(LLMConfig).where(*clauses).order_by(col(LLMConfig.created_at).desc()))
        return list(result.all())

    async def get(self, session: AsyncSession, user_id: int, config_id: int) -> LLMConfig | None:
        """Fetch a single non-deleted LLM config by ID and user, or None if not found."""
        result = await session.exec(
            select(LLMConfig).where(
                LLMConfig.id == config_id,
                col(LLMConfig.user_id) == user_id,
                col(LLMConfig.is_deleted) == False,  # noqa: E712
            )
        )
        return result.first()

    async def update(
        self,
        session: AsyncSession,
        user_id: int,
        config_id: int,
        name: str | None = None,
        model: str | None = None,
    ) -> LLMConfig:
        """Update name and/or model of an existing config. Raises ValueError if not found or duplicate name."""
        config = await self.get(session, user_id, config_id)
        if config is None:
            raise LLMConfigNotFoundError(config_id, user_id)
        before = _create_mutable_audit_snapshot(config)
        if name is not None:
            await self._assert_name_available(session, user_id, name, exclude_id=config_id)
            config.name = name
        if model is not None:
            allowed = get_models_for_provider(config.provider)
            if model not in allowed:
                raise LLMConfigValidationError(
                    _("Model '{model}' not available for provider '{provider}'. Allowed: {allowed}").format(
                        model=model, provider=config.provider, allowed=", ".join(allowed)
                    )
                )
            config.model = model
        config.update_timestamp()
        session.add(config)
        try:
            await session.flush()
        except IntegrityError as exc:
            raise LLMConfigDuplicateNameError(config.name) from exc
        await session.refresh(config)
        await record_event(
            session,
            LLMConfigUpdatedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=_target(config),
                change=AuditChange(old=before, new=_create_mutable_audit_snapshot(config)),
            ),
        )
        logger.info("Updated LLMConfig id=%s for user_id=%s", config.id, user_id)
        return config

    async def rotate_key(
        self,
        session: AsyncSession,
        user_id: int,
        config_id: int,
        api_key: str,
    ) -> LLMConfig:
        """Replace the API key for a config, updating encryption and invalidating cache."""
        config = await self.get(session, user_id, config_id)
        if config is None:
            raise LLMConfigNotFoundError(config_id, user_id)
        previous_masked_key = config.masked_key
        config.encrypted_key = self.encryption.encrypt(api_key)
        config.masked_key = mask_secret(api_key)
        config.update_timestamp()
        session.add(config)
        await session.flush()
        await session.refresh(config)
        await record_event(
            session,
            LLMConfigKeyRotatedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=_target(config),
                change=AuditChange(
                    old=_create_key_audit_snapshot(previous_masked_key),
                    new=_create_key_audit_snapshot(config.masked_key),
                ),
            ),
        )
        cache_key = self.cache.make_key(_CACHE_PREFIX, str(user_id), str(config_id))
        await self.cache.delete(cache_key)
        return config

    async def delete(self, session: AsyncSession, user_id: int, config_id: int) -> bool:
        """Soft-delete a config and evict its cache entry. Returns False if not found."""
        config = await self.get(session, user_id, config_id)
        if config is None:
            return False
        config.soft_delete()
        session.add(config)
        await session.flush()
        await record_event(
            session,
            LLMConfigDeletedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=_target(config),
                change=AuditChange(old=_create_identity_audit_snapshot(config)),
            ),
        )
        cache_key = self.cache.make_key(_CACHE_PREFIX, str(user_id), str(config_id))
        await self.cache.delete(cache_key)
        logger.info("Soft-deleted LLMConfig id=%s for user_id=%s", config_id, user_id)
        return True

    async def set_active(self, session: AsyncSession, user_id: int, config_id: int, is_active: bool) -> LLMConfig:
        """Activate or deactivate a config. Bypasses the is_active filter so inactive configs can be re-activated."""
        result = await session.exec(
            select(LLMConfig).where(
                LLMConfig.id == config_id,
                col(LLMConfig.user_id) == user_id,
                col(LLMConfig.is_deleted) == False,  # noqa: E712
            )
        )
        config = result.first()
        if config is None:
            raise LLMConfigNotFoundError(config_id, user_id)
        before = _create_mutable_audit_snapshot(config)
        config.is_active = is_active
        config.update_timestamp()
        session.add(config)
        await session.flush()
        await session.refresh(config)
        await record_event(
            session,
            LLMConfigUpdatedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=_target(config),
                change=AuditChange(old=before, new=_create_mutable_audit_snapshot(config)),
            ),
        )
        if not is_active:
            cache_key = self.cache.make_key(_CACHE_PREFIX, str(user_id), str(config_id))
            await self.cache.delete(cache_key)
        logger.info("Set LLMConfig id=%s is_active=%s for user_id=%s", config_id, is_active, user_id)
        return config

    async def resolve(self, session: AsyncSession, user_id: int, config_id: int) -> tuple[LLMConfig, str]:
        """Return (config, decrypted_api_key). Caches by (user_id, config_id). Updates last_used_at.

        Every decrypted read, cache hit or miss, records an ``llm_config.key_read``
        audit event in the caller's transaction: the credential access trail. It
        rides the caller's session rather than committing on its own so the read
        costs no second pooled connection; both callers (chat and Slack) commit
        that session right after resolving, on their error paths too, so the
        record lands whenever the turn is persisted at all.
        """
        config = await self.get(session, user_id, config_id)
        if config is None:
            raise LLMConfigNotFoundError(config_id, user_id)
        if not config.model:
            raise LLMConfigModelNotSetError(
                f"LLMConfig {config_id} has no model set. Update it via "
                f"PATCH /api/v1/llm/configs/{config_id} before use."
            )
        if not config.is_active:
            raise LLMConfigInactiveError()
        cache_key = self.cache.make_key(_CACHE_PREFIX, str(user_id), str(config_id))
        cached = await self.cache.get(cache_key)
        if cached:
            try:
                decrypted = self.encryption.decrypt(cached)
            except ValueError as exc:
                logger.warning("Cached key for config_id=%s invalid, evicting: %s", config_id, exc)
                await self.cache.delete(cache_key)
            else:
                await record_event(
                    session, LLMConfigKeyReadAuditEvent(outcome=AuditOutcome.SUCCESS, target=_target(config))
                )
                return config, decrypted

        decrypted = self.encryption.decrypt(config.encrypted_key)
        await self.cache.set(cache_key, config.encrypted_key)
        config.last_used_at = datetime.now(timezone.utc)
        session.add(config)
        await record_event(session, LLMConfigKeyReadAuditEvent(outcome=AuditOutcome.SUCCESS, target=_target(config)))
        await session.flush()
        return config, decrypted

    async def resolve_service_config(
        self, session: AsyncSession, service_user_id: int, config_id: int
    ) -> tuple[LLMConfig, str]:
        """Return a key a service account holds for other users to run on, and its decrypted API key.

        For a caller who does not own the key, such as an author of a site whose operator pays for
        the site's use. The owner is checked exactly as for a user's own key, so the pair must come
        from a record an operator wrote, never from a request. The read is recorded and cached
        like any other.

        Args:
            session: The database session the key is read through.
            service_user_id: The account that owns the key.
            config_id: The id of the key.

        Returns:
            The config and the decrypted API key.

        Raises:
            LLMServiceConfigUnavailableError: The account holds no such key, or the key is
                deactivated or has no model. The cause is logged.
        """
        try:
            return await self.resolve(session, service_user_id, config_id)
        except (LLMConfigNotFoundError, LLMConfigModelNotSetError, LLMConfigInactiveError) as exc:
            logger.error(
                "Service LLMConfig id=%s of user_id=%s cannot be used: %s",
                config_id,
                service_user_id,
                type(exc).__name__,
            )
            raise LLMServiceConfigUnavailableError() from exc
