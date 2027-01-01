from collections.abc import Collection, Sequence
from typing import Any, cast

import pydantic
from fastapi import Depends, Request
from sqlalchemy import or_
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.plugin import Plugin, UserPluginPreference
from sparkth.core.models.user import User
from sparkth.core.plugins import get_plugin_loader
from sparkth.core.plugins.config_base import PluginConfig
from sparkth.core.plugins.constants import PLUGIN_AUDIT_TARGET_TYPE, USER_PLUGIN_PREFERENCE_TARGET_TYPE
from sparkth.core.plugins.exceptions import (
    ConfigValidationError,
    PluginConfigInvalidError,
    PluginConfigUnavailable,
    PluginDisabledError,
    PluginNotConfiguredError,
)
from sparkth.core.plugins.types import PluginAccess
from sparkth.core.plugins.widgets import secret_field_names
from sparkth.lib.audit import record_event
from sparkth.lib.audit.events import (
    AuditChange,
    AuditOutcome,
    AuditTarget,
    PluginConfigCreatedAuditEvent,
    PluginConfigUpdatedAuditEvent,
    PluginEnabledChangedAuditEvent,
    PluginSystemEnabledChangedAuditEvent,
)
from sparkth.lib.auth import current_user_id, get_current_user
from sparkth.lib.config import get_plugin_adapter, get_plugin_config_schema
from sparkth.lib.db import get_async_session, session_scope
from sparkth.lib.exceptions.auth import NoAuthenticatedUser
from sparkth.lib.frontend import get_plugin_display_info
from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.lib.permissions import PLUGIN_USE, get_accessible_scope_role_assignments, get_scope_object_ids
from sparkth.lib.permissions.scopes import PLUGIN

logger = get_logger(__name__)

MISSING = object()
"""Stands in for a config key that is absent."""


async def disabled_plugin_names(user_id: int | None, session: AsyncSession) -> set[str]:
    """Names of the plugins switched off for this user, by either switch that can turn one off.

    A plugin is disabled when an administrator turned it off system-wide
    (``Plugin.enabled``) or the user turned it off for themselves (``UserPluginPreference.enabled``).
    The join is a LEFT OUTER one keyed on the user as well as the plugin, so a plugin the
    user has no preference on stays in play and another user's preference never answers
    for this one. With no user, the join matches no preference and only the system-wide
    switch applies.

    Answers "which plugins are off?" rather than "which are on?" on purpose. A plugin with
    no registry row (one that has never reached ``get_or_create_all``), or with no
    preference row for this user, is absent from the result and so stays reachable.
    Soft-deleted plugin and preference rows are ignored.

    One query serves a whole request, so a caller checking many plugins does not issue a
    query per plugin.

    Args:
        user_id: The user to answer for, or None to apply only the system-wide switch.
        session: The async database session to read through.

    Returns:
        The set of disabled plugin names, empty when every plugin is on for this user.
    """
    # cast: SQLModel types a column comparison as bool, so the composed ON clause does not
    # satisfy outerjoin's signature without it.
    on_clause = cast(
        Any,
        (UserPluginPreference.plugin_id == Plugin.id)
        & (UserPluginPreference.user_id == user_id)
        & (UserPluginPreference.deleted_at == None),
    )
    statement = (
        select(Plugin.name)
        .outerjoin(UserPluginPreference, on_clause)
        .where(Plugin.deleted_at == None, or_(col(Plugin.enabled) == False, col(UserPluginPreference.enabled) == False))
    )
    result = await session.exec(statement)
    return set(result.all())


async def get_allowed_plugin_names(user: User, session: AsyncSession) -> set[str] | None:
    """Get the names of the plugins a user may use.

    Args:
        user: The user to answer for.
        session: The database session to read through.

    Returns:
        The plugin names, or ``None`` when the user may use every plugin. The set is empty when the user may
        use none.
    """
    accessible_scope_objects = await get_accessible_scope_role_assignments(user, PLUGIN_USE, PLUGIN, session)
    # A plugin's name is its scope object id.
    return get_scope_object_ids(accessible_scope_objects)


async def get_caller_plugin_access(session: AsyncSession) -> PluginAccess:
    """Get the plugins the current caller has switched off and the plugins they may use.

    - With no authenticated user bound, only the system-wide switch applies and every plugin is allowed.
    - A bound user with no user row may use no plugin.

    Args:
        session: The async database session to read through.

    Returns:
        The caller's plugin access.
    """
    try:
        user_id = current_user_id()
    except NoAuthenticatedUser:
        logger.info("No authenticated user; applying only the system-wide plugin switch")
        return PluginAccess(frozenset(await disabled_plugin_names(None, session)), None)
    user = await session.get(User, user_id)
    if user is None:
        logger.warning("User %s no longer exists; allowing no plugin", user_id)
        return PluginAccess(frozenset(await disabled_plugin_names(user_id, session)), frozenset())
    allowed_plugins = await get_allowed_plugin_names(user, session)
    return PluginAccess(
        frozenset(await disabled_plugin_names(user_id, session)),
        None if allowed_plugins is None else frozenset(allowed_plugins),
    )


async def load_plugin_config[ConfigT: PluginConfig](plugin_name: str, config_class: type[ConfigT]) -> ConfigT:
    """Load the calling user's stored settings for a plugin as ``config_class``.

    The caller is the user bound to this request (``current_user_id``), never an argument,
    so a tool cannot be steered into reading someone else's settings.

    Args:
        plugin_name: The registered name of the plugin whose settings to read.
        config_class: The plugin's config model the stored settings are validated into.

    Returns:
        The validated config.

    Raises:
        NoAuthenticatedUser: no user is bound, checked before any database work.
        PluginNotConfiguredError: the user has no row or an empty config.
        PluginConfigInvalidError: the saved config fails validation. Only the failing field
            names are logged, never their values.
    """
    user_id = current_user_id()
    statement = (
        select(UserPluginPreference)
        .join(Plugin)
        .where(
            Plugin.name == plugin_name,
            UserPluginPreference.user_id == user_id,
            UserPluginPreference.deleted_at == None,
            Plugin.deleted_at == None,
        )
    )
    async with session_scope() as session:
        row = (await session.exec(statement)).one_or_none()
    info = get_plugin_display_info(plugin_name)
    display_name = info.display_name if info else plugin_name
    if row is None or not row.config:
        raise PluginNotConfiguredError(display_name)
    try:
        return config_class.model_validate(row.config)
    except pydantic.ValidationError as exc:
        fields = [".".join(str(part) for part in error["loc"]) for error in exc.errors()]
        logger.warning("Stored %s settings for user %s are invalid: fields %s", plugin_name, user_id, fields)
        raise PluginConfigInvalidError(display_name) from None


async def get_disabled_plugins(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> set[str]:
    """The plugins switched off for the requesting user, as a route dependency.

    Reuses the set ``PluginAccessMiddleware`` left on ``request.state`` when it has already
    read the switches for this request's caller, rather than running the same query again.
    The gate writes it beside ``request.state.user``, from this request's own token, so the
    answer is the one this dependency would have computed. A request the gate never
    identified falls through to ``disabled_plugin_names``.
    """
    cached = getattr(request.state, "disabled_plugins", None)
    if isinstance(cached, set):
        return cached
    return await disabled_plugin_names(cast(int, current_user.id), session)


def get_plugin_service() -> PluginService:
    return PluginService()


class PluginService:
    """
    Business logic related to Plugin persistence and state.
    """

    @staticmethod
    def config_with_schema_keys(schema: dict[str, Any], config: dict[str, Any] | None) -> dict[str, Any]:
        """
        Stored config, with every schema key it lacks present as None.

        The settings UI renders one field per key it receives, so a plugin whose config
        was never saved -- an empty dict, as created by enabling it -- must still report
        its declared fields.
        """
        initial_config: dict[str, Any] = {}
        if "properties" in schema:
            initial_config = {key: None for key in schema["properties"].keys()}
        return {**initial_config, **(config or {})}

    @staticmethod
    def validate_user_config(plugin: Plugin, user_config: dict[str, Any]) -> dict[str, Any]:
        """
        Validate and normalize user configuration against plugin's Pydantic config model.

        Uses the plugin.config_schema directly instead of dynamically loading config.py.

        Raises:
            PluginConfigUnavailable: if the plugin has no config class or it is not a PluginConfig subclass
            ConfigValidationError: if the submitted config fails validation
        """

        config_class = get_plugin_config_schema(plugin.name)
        if not config_class:
            logger.error(f"Plugin '{plugin.name}' config class is missing or invalid")
            raise PluginConfigUnavailable(
                _("Plugin '{name}' cannot be configured at this time.").format(name=plugin.name)
            )

        if not issubclass(config_class, PluginConfig):
            logger.error(
                f"'{plugin.name.title()}Config' must inherit from sparkth.core.plugins.config_base.PluginConfig"
            )
            raise PluginConfigUnavailable(
                _("Plugin '{name}' cannot be configured at this time.").format(name=plugin.name)
            )

        try:
            validated_config = config_class(**user_config)
        except pydantic.ValidationError as e:
            raise ConfigValidationError(
                "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())
            )

        return validated_config.model_dump(mode="json")

    @staticmethod
    async def apply_preprocess(
        plugin_name: str,
        session: AsyncSession,
        user_id: int,
        incoming_config: dict[str, Any],
    ) -> dict[str, Any]:
        """Run the plugin's preprocess adapter if one is registered."""
        adapter = get_plugin_adapter(plugin_name)
        if adapter:
            return await adapter.preprocess_config(
                session=session,
                user_id=user_id,
                incoming_config=incoming_config,
            )
        return incoming_config

    @staticmethod
    async def apply_postprocess(
        plugin_name: str,
        session: AsyncSession,
        user_id: int,
        stored_config: dict[str, Any],
    ) -> dict[str, Any]:
        """Run the plugin's postprocess adapter if one is registered."""
        adapter = get_plugin_adapter(plugin_name)
        if adapter:
            return await adapter.postprocess_config(
                session=session,
                user_id=user_id,
                stored_config=stored_config,
            )
        return stored_config

    @staticmethod
    async def apply_cache_sync(
        plugin_name: str,
        session: AsyncSession,
        user_id: int,
        stored_config: dict[str, Any],
    ) -> None:
        adapter = get_plugin_adapter(plugin_name)
        if adapter:
            await adapter.sync_cache(session=session, user_id=user_id, stored_config=stored_config)

    async def get_by_name(self, session: AsyncSession, name: str) -> Plugin | None:
        statement = select(Plugin).where(Plugin.name == name, Plugin.deleted_at == None)
        result = await session.exec(statement)
        return result.one_or_none()

    async def get_or_create_all(self) -> None:
        """
        Ensure every loaded plugin has a row in the database.

        Called once at startup. Fetches existing plugins in a single query and
        upserts all loaded plugins in one transaction. Only ``config_schema`` is
        refreshed on existing rows — ``enabled`` is left untouched so a plugin
        switched off system-wide stays off across restarts.
        """
        loaded = get_plugin_loader().get_loaded_plugins()
        async with session_scope() as session:
            result = await session.exec(select(Plugin).where(Plugin.deleted_at == None))
            existing = {plugin.name: plugin for plugin in result.all()}

            for _name, plugin_instance in loaded:
                config_class = get_plugin_config_schema(plugin_instance.name)
                schema = config_class.model_json_schema() if config_class else {}
                current = existing.get(plugin_instance.name)
                if current is None:
                    # New plugins are enabled by default and considered core.
                    session.add(Plugin(name=plugin_instance.name, config_schema=schema, is_core=True, enabled=True))
                elif current.config_schema != schema:
                    current.config_schema = schema

            await session.commit()

    async def get_all(
        self,
        session: AsyncSession,
        include_disabled: bool = True,
        include_deleted: bool = False,
    ) -> Sequence[Plugin]:
        """
        Get all plugins.

        Args:
            session: Database session
            include_disabled: Whether to include disabled plugins
            include_deleted: Whether to include soft-deleted plugins

        Returns:
            list of Plugin objects
        """
        statement = select(Plugin)

        if not include_deleted:
            statement = statement.where(Plugin.deleted_at == None)

        if not include_disabled:
            statement = statement.where(Plugin.enabled == True)

        result = await session.exec(statement)
        return result.all()

    async def get_preference_map(
        self,
        session: AsyncSession,
        user_id: int | None,
    ) -> dict[str, UserPluginPreference]:
        statement = (
            select(UserPluginPreference, Plugin)
            .join(Plugin)
            .where(
                UserPluginPreference.user_id == user_id,
                UserPluginPreference.deleted_at == None,
                Plugin.deleted_at == None,
            )
        )
        result = await session.exec(statement)
        results = result.all()

        return {plugin.name: preference for preference, plugin in results}

    async def get_preference(
        self,
        session: AsyncSession,
        user_id: int | None,
        plugin_id: int | None,
    ) -> UserPluginPreference | None:
        statement = select(UserPluginPreference).where(
            UserPluginPreference.user_id == user_id,
            UserPluginPreference.plugin_id == plugin_id,
            UserPluginPreference.deleted_at == None,
        )
        result = await session.exec(statement)
        return result.one_or_none()

    async def update_preference_enabled(
        self,
        session: AsyncSession,
        user_id: int,
        plugin_id: int,
        enabled: bool,
    ) -> UserPluginPreference:
        preference = await self.get_preference(
            session,
            user_id,
            plugin_id,
        )

        # A missing row means the plugin was enabled by default.
        previously_enabled = preference.enabled if preference else True
        if preference:
            preference.enabled = enabled
        else:
            preference = UserPluginPreference(
                user_id=user_id,
                plugin_id=plugin_id,
                enabled=enabled,
                config={},
            )
            session.add(preference)
        await session.flush()
        plugin_name = await self._plugin_name(session, plugin_id)
        await record_event(
            session,
            PluginEnabledChangedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type=USER_PLUGIN_PREFERENCE_TARGET_TYPE, id=str(preference.id)),
                change=AuditChange(
                    old=self._create_enabled_audit_snapshot(plugin_name, previously_enabled),
                    new=self._create_enabled_audit_snapshot(plugin_name, enabled),
                ),
            ),
        )

        await session.commit()
        await session.refresh(preference)

        return preference

    async def update_system_enabled(self, plugin: Plugin, enabled: bool, session: AsyncSession) -> None:
        """Switch the plugin on or off for every user and record the change.

        Flushes without committing, so the switch and its audit row commit or roll back together.
        Setting the value it already has changes and records nothing.
        """
        if plugin.enabled == enabled:
            return
        previously_enabled = plugin.enabled
        plugin.enabled = enabled
        await record_event(
            session,
            PluginSystemEnabledChangedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type=PLUGIN_AUDIT_TARGET_TYPE, id=str(plugin.id)),
                change=AuditChange(
                    old=self._create_enabled_audit_snapshot(plugin.name, previously_enabled),
                    new=self._create_enabled_audit_snapshot(plugin.name, enabled),
                ),
            ),
        )

    @staticmethod
    async def _plugin_name(session: AsyncSession, plugin_id: int) -> str | None:
        return (await session.exec(select(Plugin.name).where(col(Plugin.id) == plugin_id))).first()

    @staticmethod
    def _create_enabled_audit_snapshot(plugin_name: str | None, enabled: bool | None) -> dict[str, Any]:
        return {"plugin": plugin_name, "enabled": enabled}

    @staticmethod
    def _create_config_audit_snapshot(plugin_name: str | None, config: dict[str, Any]) -> dict[str, Any]:
        """What an audit event records about a plugin config: the key names only.

        Plugin configs are mostly credentials under plugin-specific key names
        (``lms_password``, ``api_key``, ...) that key-based redaction cannot be
        trusted to recognise, so no value is ever snapshotted.
        """
        return {"plugin": plugin_name, "keys": sorted(config)}

    @staticmethod
    def _create_config_update_audit_snapshot(
        plugin_name: str | None,
        previous_config: dict[str, Any],
        config: dict[str, Any],
        secret_names: Collection[str],
    ) -> dict[str, Any]:
        """The key-names snapshot plus ``changed`` and ``secret_changed``; never a value."""
        changed = sorted(
            name
            for name in previous_config.keys() | config.keys()
            if previous_config.get(name, MISSING) != config.get(name, MISSING)
        )
        return {
            **PluginService._create_config_audit_snapshot(plugin_name, config),
            "changed": changed,
            "secret_changed": any(name in secret_names for name in changed),
        }

    async def create_preference(
        self, session: AsyncSession, user_id: int, plugin_id: int, user_config: dict[str, Any]
    ) -> UserPluginPreference:
        preference = UserPluginPreference(user_id=user_id, plugin_id=plugin_id, enabled=True, config=user_config)

        session.add(preference)
        await session.flush()
        plugin_name = await self._plugin_name(session, plugin_id)
        await record_event(
            session,
            PluginConfigCreatedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type=USER_PLUGIN_PREFERENCE_TARGET_TYPE, id=str(preference.id)),
                change=AuditChange(new=self._create_config_audit_snapshot(plugin_name, user_config)),
            ),
        )
        await session.commit()
        await session.refresh(preference)
        return preference

    async def update_preference_config(
        self,
        session: AsyncSession,
        user_id: int,
        plugin: Plugin,
        user_config: dict[str, Any],
    ) -> UserPluginPreference:
        if plugin.id is None:
            raise RuntimeError("Plugin must be persisted before saving a preference for it")

        preference = await self.get_preference(
            session,
            user_id,
            plugin.id,
        )

        if preference:
            if not preference.enabled:
                raise PluginDisabledError(_("Cannot update plugin configuration while the plugin is disabled"))
            merged_config = {**preference.config, **user_config}
        else:
            merged_config = user_config

        config_class = get_plugin_config_schema(plugin.name)
        if config_class:
            known_fields = set(config_class.model_fields.keys())
            merged_config = {k: v for k, v in merged_config.items() if k in known_fields}

        # Run adapter preprocessing on the full merged config so cross-field
        # validators see the complete final state, not just the partial incoming dict.
        merged_config = await PluginService.apply_preprocess(plugin.name, session, user_id, merged_config)

        validated_config = self.validate_user_config(plugin, merged_config)

        previous_config = preference.config if preference else {}
        if preference:
            preference.config = validated_config
        else:
            preference = UserPluginPreference(
                user_id=user_id,
                plugin_id=plugin.id,
                enabled=True,
                config=validated_config,
            )
            session.add(preference)

        await session.flush()
        await record_event(
            session,
            PluginConfigUpdatedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type=USER_PLUGIN_PREFERENCE_TARGET_TYPE, id=str(preference.id)),
                change=AuditChange(
                    old=self._create_config_audit_snapshot(plugin.name, previous_config),
                    new=self._create_config_update_audit_snapshot(
                        plugin.name, previous_config, validated_config, secret_field_names(plugin.config_schema)
                    ),
                ),
            ),
        )
        await session.refresh(preference)

        return preference
