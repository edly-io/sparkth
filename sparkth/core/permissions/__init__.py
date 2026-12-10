"""Core scoped-RBAC permissions: the vocabulary and the FastAPI gate.

Holds the :class:`Permission` class and the ``PERMISSIONS`` hook (the permission
vocabulary), the shipped core permissions, the ``Permission.require*`` FastAPI
dependency layer, and the ``get_permission`` / ``get_permission_scope`` lookups. The gate
asks the read-side engine whether a user holds a permission. Assigning and revoking roles
lives apart from this module.

The public surface is re-exported from ``sparkth.lib.permissions`` — application code
and plugins import from there, never from this module directly.
"""

from collections.abc import Awaitable, Callable
from typing import NoReturn

from fastapi import Depends, HTTPException, status
from sqlalchemy import ColumnElement
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.i18n import gettext_noop
from sparkth.core.models.user import User
from sparkth.core.permissions.dependencies import get_scope_path_dependency
from sparkth.core.permissions.engine import can, get_accessible_scope_object_ids, get_accessible_scope_role_assignments
from sparkth.core.permissions.enums import PermissionRisk
from sparkth.core.permissions.exceptions import PermissionNotFound
from sparkth.core.permissions.scopes import GLOBAL, GROUP, PLUGIN, ROLE, USER, WHITELIST, PermissionScope
from sparkth.core.permissions.scopes.mixins import SCOPE_OBJECT_MODELS, ScopeObjectMixin
from sparkth.lib.audit import record_event_now
from sparkth.lib.audit.events import AuditOutcome, AuditTarget, PermissionDeniedAuditEvent
from sparkth.lib.auth import get_current_user
from sparkth.lib.db import get_async_session
from sparkth.lib.hooks import KeyedItemHook
from sparkth.lib.i18n import _


def _describe_checked_scope(permission_scope: PermissionScope, scope_path: str | None) -> str:
    """Name the checked scope for a denial record: ``scope=<name>``, then ``:<object id>`` when it has one."""
    name, object_id = permission_scope.scope_chain(scope_path)[0]
    return f"scope={name}" if object_id is None else f"scope={name}:{object_id}"


class Permission:
    """A permission a role can hold, and what it is for as people read it.

    Attributes:
        name: The name checks and grants refer to it by.
        label: The name people see for it, such as "Create roles".
        description: One sentence on what it allows.
        category: The group it is listed under.
        scopes: The scopes it declares. It can be granted at each of them.
        allowed_at_parent_scopes: Whether it can also be granted at every parent of those scopes.
        grantable_scopes: Every scope it can be granted at.
        risks: The reasons to think twice before granting it.
        requires: The permissions a holder also needs for it to be of use. None is declared today, as
            the permission system has no hierarchy yet.
    """

    def __init__(
        self,
        name: str,
        label: str = "",
        description: str = "",
        category: str = "",
        scopes: tuple[PermissionScope, ...] = (GLOBAL,),
        allowed_at_parent_scopes: bool = True,
        risks: tuple[PermissionRisk, ...] = (),
        requires: tuple["Permission", ...] = (),
    ) -> None:
        """Create a permission without registering it.

        Args:
            name: The name checks and grants refer to it by.
            label: The name people see for it, such as "Create roles".
            description: One sentence on what it allows.
            category: The group it is listed under.
            scopes: The scopes it declares. It can be granted at each of them.
            allowed_at_parent_scopes: Whether it can also be granted at every parent of those scopes.
            risks: The reasons to think twice before granting it.
            requires: The permissions a holder also needs for it to be of use.
        """
        self.name = name
        self.label = label
        self.description = description
        self.category = category
        self.scopes = scopes
        self.allowed_at_parent_scopes = allowed_at_parent_scopes
        self.risks = risks
        self.requires = requires
        self.grantable_scopes = self._get_grantable_scopes()

    @classmethod
    def create(
        cls,
        name: str,
        label: str,
        description: str,
        category: str,
        scopes: tuple[PermissionScope, ...],
        allowed_at_parent_scopes: bool = True,
        risks: tuple[PermissionRisk, ...] = (),
        requires: tuple["Permission", ...] = (),
    ) -> "Permission":
        """Create a permission and register it.

        Declare every permission this way. A permission built with the constructor is not registered,
        and an unregistered permission authorizes nothing.

        Args:
            name: The name checks and grants refer to it by.
            label: The name people see for it, such as "Create roles".
            description: One sentence on what it allows.
            category: The group it is listed under.
            scopes: The scopes it declares. It can be granted at each of them.
            allowed_at_parent_scopes: Whether it can also be granted at every parent of those scopes.
            risks: The reasons to think twice before granting it.
            requires: The permissions a holder also needs for it to be of use.

        Returns:
            The registered permission.

        Raises:
            ValueError: A permission with that name is already registered.
        """
        permission = cls(name, label, description, category, scopes, allowed_at_parent_scopes, risks, requires)
        PERMISSIONS.add_item(permission)
        return permission

    def _get_grantable_scopes(self) -> frozenset[PermissionScope]:
        """Work out the scopes this permission can be granted at.

        Returns:
            Its own scopes alone when it is not allowed at parent scopes. Otherwise its scopes and every
            parent of them.
        """
        grantable_scopes = set(self.scopes)
        if self.allowed_at_parent_scopes:
            for scope in self.scopes:
                grantable_scopes.update(scope.get_parents())
        return frozenset(grantable_scopes)

    def is_grantable_at(self, permission_scope: PermissionScope) -> bool:
        """Return whether this permission can be granted at ``permission_scope``.

        Args:
            permission_scope: The scope to ask about.

        Returns:
            True if ``permission_scope`` is one of the scopes it can be granted at.
        """
        return permission_scope in self.grantable_scopes

    async def _deny(self, permission_scope: PermissionScope, scope_path: str | None) -> NoReturn:
        """Record the refusal as a ``permission.denied`` audit event, then raise 403.

        The write is fail-closed: if it fails, the error propagates and the request fails instead
        of returning 403.
        """
        await self.record_denial(permission_scope, scope_path)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_("Permission denied"))

    def _require_permission(
        self,
        permission_scope: PermissionScope,
        scope_param: str | None,
        scope_object_id: str | Callable[..., Awaitable[str | int | ScopeObjectMixin | None]] | None,
    ) -> Callable[..., Awaitable[User]]:
        """Build the FastAPI dependency enforcing this permission at ``permission_scope``.

        FastAPI cannot inject the scope, ``scope_param`` or ``scope_object_id`` (they are fixed when
        the route is declared, not per request), so this returns a closure that captures them and
        declares only the sub-dependencies FastAPI does resolve: the current user, the DB session,
        then the checked object's scope path. The user comes first, so an unauthenticated request
        is refused with 401 before any object lookup runs.

        The dependency returns the authenticated ``User`` on success; a failed permission check
        raises 403.

        Before raising the 403 the refusal is recorded as a ``permission.denied`` audit event
        in its own transaction, so it survives the request's rollback.
        The write is fail-closed: if it fails, the error propagates and the request fails
        instead of returning 403.
        """

        async def dependency(
            current_user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_async_session),
            scope_path: str | None = Depends(get_scope_path_dependency(permission_scope, scope_param, scope_object_id)),
        ) -> User:
            if not await can(current_user, self, permission_scope, scope_path, session):
                await self._deny(permission_scope, scope_path)
            return current_user

        return dependency

    def require(
        self, permission_scope: PermissionScope, scope_param: str | None = None
    ) -> Callable[..., Awaitable[User]]:
        """Return a FastAPI dependency enforcing this permission at a scope.

        The path the check runs at depends on the id in ``scope_param``:

        - An id of a stored object, in a scope that has a table model, is checked at the path stored
          for the object, so a role assignment at an ancestor object authorizes it.
        - An id with no stored object is checked at a path of one segment.
        - Every id of a scope that has no table model is checked at a path of one segment too.

        An objectless scope takes no ``scope_param``; an object-bearing scope needs one. Any other
        combination is a wiring error and raises ``ValueError`` at definition time. A route whose
        object does not come from a path parameter uses :meth:`require_for_object`.

        Args:
            permission_scope: The scope to check at, as a declared ``PermissionScope`` object
                (e.g. ``GLOBAL``, ``WHITELIST``, your ``COURSE``). Pass the registered instance,
                not its name — this keeps scope references object-based, like the RBAC engine
                functions, so a typo is an import error rather than a silent lookup miss.
            scope_param: The route path parameter carrying the scope object id, resolved from
                ``request.path_params`` per request. A ``scope_param`` the route does not provide
                raises 500 (a wiring error, never a silent 403).

        Returns:
            A FastAPI dependency that gives the authenticated user when the check passes.
        """
        permission_scope.validate_names_object(scope_param is not None)
        return self._require_permission(permission_scope, scope_param, None)

    def require_globally(self) -> Callable[..., Awaitable[User]]:
        """Return a FastAPI dependency enforcing this permission at the GLOBAL scope.

        The dependency resolves the current user, checks the permission with no scope object
        id, returns the authenticated ``User`` on success, and raises 403 otherwise.
        """
        return self._require_permission(GLOBAL, None, None)

    def require_for_object(
        self,
        permission_scope: PermissionScope,
        scope_object_id: str | Callable[..., Awaitable[str | int | ScopeObjectMixin | None]],
    ) -> Callable[..., Awaitable[User]]:
        """Return a FastAPI dependency enforcing this permission at one object of a scope.

        The path the check runs at depends on what ``scope_object_id`` gives:

        - An id of a stored object, in a scope that has a table model, is checked at the path stored
          for the object, so a role assigned at an ancestor object authorizes it too.
        - An id with no stored object is checked at a path of one segment.
        - Every id of a scope that has no table model is checked at a path of one segment too.
        - A record is checked at its own ``scope_path``, with no lookup, so a role assigned at an
          ancestor object authorizes it too.
        - ``None`` is checked at the scope itself, so a caller holding the permission only at objects
          is refused with 403 and cannot tell a missing object from one they may not access. The route
          then raises its own not-found after the check passes.

        Args:
            permission_scope: The object-bearing scope to check at. An objectless scope raises
                ``ValueError`` at definition time.
            scope_object_id: A fixed id string, or an async FastAPI dependency returning the id as a
                ``str`` or ``int``, a ``ScopeObjectMixin`` record, or ``None`` when the object does not exist.
                The dependency runs after authentication and before the permission check.

        Returns:
            A FastAPI dependency that gives the authenticated user when the check passes.
        """
        permission_scope.validate_names_object(True)
        return self._require_permission(permission_scope, None, scope_object_id)

    def require_for_any_object(self, permission_scope: PermissionScope) -> Callable[..., Awaitable[set[str] | None]]:
        """Return a FastAPI dependency for a route that names no object, such as a list route.

        The dependency returns the ids of the ``permission_scope`` objects at which the caller holds
        this permission, or ``None`` when a role assignment at an objectless ancestor covers every object. A
        caller who holds it at no object is refused with 403 and a ``permission.denied`` audit
        event. The route filters its query by the returned ids.

        Two kinds of scope cannot be listed this way:

        - An objectless scope names no objects to list.
        - A scope under an ancestor object cannot be listed by ids, because a set of ids cannot say which
          objects a role assignment at the ancestor object covers. It needs a table model and the list
          gate that takes a model.

        Args:
            permission_scope: The scope whose objects the route lists.

        Returns:
            The ids of the objects the caller holds the permission at, or ``None`` when a role assignment
            at an objectless ancestor covers every object. A caller who holds it nowhere is refused with
            403, so the route never receives an empty set.

        Raises:
            ValueError: The scope is objectless or has an ancestor object. Raised when the route is
                defined.
        """
        permission_scope.validate_listable()
        permission_scope.validate_flat()

        async def dependency(
            current_user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_async_session),
        ) -> set[str] | None:
            accessible_ids = await get_accessible_scope_object_ids(current_user, self, permission_scope, session)
            if accessible_ids is not None and not accessible_ids:
                await self._deny(permission_scope, None)
            return accessible_ids

        return dependency

    def require_for_any_record(
        self, model: type[ScopeObjectMixin]
    ) -> Callable[..., Awaitable[ColumnElement[bool] | None]]:
        """Return a FastAPI dependency that tells a list route which records the caller may see.

        The route lists the records of a table model. The dependency gives a query condition for the
        route to add to its own query. What it gives depends on where the caller holds this permission:

        - At an objectless ancestor scope: ``None``, because every record is covered and nothing needs
          filtering.
        - At a record, or at an ancestor object of a record: a condition that matches those records.
        - At objects that cover no stored record: a condition that matches nothing, so the route lists
          nothing.
        - Nowhere: the caller is refused with 403, and a ``permission.denied`` audit event is recorded.

        Args:
            model: The table model whose records the route lists.

        Returns:
            The dependency for the route to declare.

        Raises:
            ValueError: The model's scope is objectless, the model is not the table model registered for
                its scope, or the model overrides ``scope_path``. Raised when the route is defined.
        """
        model.scope.validate_listable()
        if SCOPE_OBJECT_MODELS.get(model.scope.name) is not model:
            raise ValueError(f"{model.__name__} must be a table model of scope {model.scope.name!r}")
        # The condition reads the stored parent path, so it cannot follow a path the model works out itself.
        if model.scope_path is not ScopeObjectMixin.scope_path:
            raise ValueError(f"{model.__name__} overrides scope_path, so its records cannot be listed by path")

        async def dependency(
            current_user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_async_session),
        ) -> ColumnElement[bool] | None:
            role_assignments = await get_accessible_scope_role_assignments(current_user, self, model.scope, session)
            if role_assignments is None:
                return None
            if not role_assignments:
                await self._deny(model.scope, None)
            return model.get_accessible_filter(role_assignments)

        return dependency

    async def record_denial(self, permission_scope: PermissionScope, scope_path: str | None) -> None:
        """Record a ``permission.denied`` audit event for this permission at the checked scope.

        The event is written in its own transaction, so it survives the caller's rollback. The
        write is fail-closed: if it fails, the error propagates.
        """
        await record_event_now(
            PermissionDeniedAuditEvent(
                outcome=AuditOutcome.DENIED,
                target=AuditTarget(type="permission", id=self.name),
                error_detail=_describe_checked_scope(permission_scope, scope_path),
            )
        )


# Every permission the platform knows; Permission.create() registers each one here.
# This hook is the single source of truth — get_permission() resolves names against it.
PERMISSIONS: KeyedItemHook[str, Permission] = KeyedItemHook(lambda permission: permission.name)


def get_permission(name: str) -> Permission:
    """Return the registered permission named ``name``, or raise PermissionNotFound."""
    permission = PERMISSIONS.get(name)
    if permission is None:
        raise PermissionNotFound(name)
    return permission


# Core Permissions shipped with the application. Each says what it is for, under the category
# it is listed in.
_USERS_AND_ACCESS = gettext_noop("Users & access")
_REGISTRATION_WHITELIST = gettext_noop("Registration whitelist")
_ANALYTICS_AND_AUDIT = gettext_noop("Analytics & audit")
_AI_KEYS = gettext_noop("AI keys")
_PLUGINS_AND_FILES = gettext_noop("Plugins & files")

# The email-whitelist permissions gate the registration email whitelist.
EMAIL_WHITELIST_READ = Permission.create(
    "email.whitelist.read",
    gettext_noop("See the whitelist"),
    gettext_noop("View which emails and domains may sign up."),
    _REGISTRATION_WHITELIST,
    (WHITELIST,),
)
EMAIL_WHITELIST_CREATE = Permission.create(
    "email.whitelist.create",
    gettext_noop("Add to the whitelist"),
    gettext_noop("Let a new email or domain sign up."),
    _REGISTRATION_WHITELIST,
    (WHITELIST,),
)
EMAIL_WHITELIST_DELETE = Permission.create(
    "email.whitelist.delete",
    gettext_noop("Remove from the whitelist"),
    gettext_noop("Stop an email or domain from signing up."),
    _REGISTRATION_WHITELIST,
    (WHITELIST,),
    risks=(PermissionRisk.DELETES,),
)

# The role-management permissions gate the role-management API (sparkth/api/v1/permissions).
# Giving a role and taking it away have permissions of their own, checked at the role being changed.
ROLE_CREATE = Permission.create(
    "role.create",
    gettext_noop("Create roles"),
    gettext_noop("Add new roles."),
    _USERS_AND_ACCESS,
    (GLOBAL,),
    risks=(PermissionRisk.DELEGATES_ACCESS,),
)
ROLE_READ = Permission.create(
    "role.read",
    gettext_noop("See roles"),
    gettext_noop("Open the list of roles, what each one allows and who holds it."),
    _USERS_AND_ACCESS,
    (ROLE,),
    risks=(PermissionRisk.PRIVATE_DATA,),
)
ROLE_UPDATE = Permission.create(
    "role.update",
    gettext_noop("Edit roles"),
    gettext_noop("Rename roles and change their permissions."),
    _USERS_AND_ACCESS,
    (ROLE,),
    risks=(PermissionRisk.DELEGATES_ACCESS,),
)
ROLE_DELETE = Permission.create(
    "role.delete",
    gettext_noop("Delete roles"),
    gettext_noop("Delete custom roles and take them away from everyone."),
    _USERS_AND_ACCESS,
    (ROLE,),
    risks=(PermissionRisk.DELETES,),
)
ROLE_ASSIGN = Permission.create(
    "role.assign",
    gettext_noop("Give roles"),
    gettext_noop("Give a role to people or groups."),
    _USERS_AND_ACCESS,
    (ROLE,),
    risks=(PermissionRisk.DELEGATES_ACCESS,),
)
ROLE_REVOKE = Permission.create(
    "role.revoke",
    gettext_noop("Take roles away"),
    gettext_noop("Take a role away from people or groups."),
    _USERS_AND_ACCESS,
    (ROLE,),
)

# The group-management permissions gate the group-management API (sparkth/api/v1/permissions).
# Adding and removing members have permissions of their own; group-role grants are gated by the
# role-assignment permissions.
GROUP_CREATE = Permission.create(
    "group.create",
    gettext_noop("Create groups"),
    gettext_noop("Add new groups."),
    _USERS_AND_ACCESS,
    (GLOBAL,),
)
GROUP_READ = Permission.create(
    "group.read",
    gettext_noop("See groups"),
    gettext_noop("Open groups and their members."),
    _USERS_AND_ACCESS,
    (GROUP,),
    risks=(PermissionRisk.PRIVATE_DATA,),
)
GROUP_UPDATE = Permission.create(
    "group.update",
    gettext_noop("Edit groups"),
    gettext_noop("Rename groups and change their description."),
    _USERS_AND_ACCESS,
    (GROUP,),
    risks=(PermissionRisk.DELEGATES_ACCESS,),
)
GROUP_DELETE = Permission.create(
    "group.delete",
    gettext_noop("Delete groups"),
    gettext_noop("Delete groups and take their roles away from their members."),
    _USERS_AND_ACCESS,
    (GROUP,),
    risks=(PermissionRisk.DELETES,),
)
GROUP_MEMBER_ADD = Permission.create(
    "group.member.add",
    gettext_noop("Add group members"),
    gettext_noop("Add people to groups, giving them the group's roles."),
    _USERS_AND_ACCESS,
    (GROUP,),
    risks=(PermissionRisk.DELEGATES_ACCESS,),
)
GROUP_MEMBER_REMOVE = Permission.create(
    "group.member.remove",
    gettext_noop("Remove group members"),
    gettext_noop("Take people out of groups, and the group's roles with them."),
    _USERS_AND_ACCESS,
    (GROUP,),
)

# Reading the permission vocabulary itself (the assignable-permissions listing), distinct from
# reading roles.
PERMISSION_READ = Permission.create(
    "permission.read",
    gettext_noop("See permissions"),
    gettext_noop("List the permissions a role can hold."),
    _USERS_AND_ACCESS,
    (GLOBAL,),
)

# The analytics read permission gates the in-app analytics dashboards / read API.
ANALYTICS_READ = Permission.create(
    "analytics.read",
    gettext_noop("View analytics"),
    gettext_noop("Open the analytics dashboards and run Explore queries."),
    _ANALYTICS_AND_AUDIT,
    (PLUGIN,),
)

# The audit read permission gates querying and exporting the audit trail.
AUDIT_READ = Permission.create(
    "audit.read",
    gettext_noop("View the audit log"),
    gettext_noop("Read and export the record of every access change."),
    _ANALYTICS_AND_AUDIT,
    (GLOBAL,),
    risks=(PermissionRisk.PRIVATE_DATA,),
)

# Reading user identities: actor names in analytics (Explore and its saved views), and listing and
# reading users with their email addresses through the users API.
USER_READ = Permission.create(
    "user.read",
    gettext_noop("See information about users"),
    gettext_noop("List the users in Sparkth with their information."),
    _USERS_AND_ACCESS,
    (GLOBAL,),
    risks=(PermissionRisk.PRIVATE_DATA,),
)

# LLM provider configurations, each checked at the user scope of the config's owner.
LLM_CONFIG_CREATE = Permission.create(
    "llm.config.create",
    gettext_noop("Add AI keys"),
    gettext_noop("Save a new AI provider and key."),
    _AI_KEYS,
    (USER,),
)
LLM_CONFIG_READ = Permission.create(
    "llm.config.read",
    gettext_noop("See AI key settings"),
    gettext_noop("View saved AI providers and models."),
    _AI_KEYS,
    (USER,),
)
LLM_CONFIG_UPDATE = Permission.create(
    "llm.config.update",
    gettext_noop("Change AI keys"),
    gettext_noop("Edit, rotate or switch the active AI key."),
    _AI_KEYS,
    (USER,),
)
LLM_CONFIG_DELETE = Permission.create(
    "llm.config.delete",
    gettext_noop("Delete AI keys"),
    gettext_noop("Remove saved AI keys."),
    _AI_KEYS,
    (USER,),
)

# Using a plugin's feature routes, checked at the plugin scope of the plugin's name.
PLUGIN_USE = Permission.create(
    "plugin.use",
    gettext_noop("Use plugins"),
    gettext_noop("Use a plugin's features, such as Compose or Google Drive."),
    _PLUGINS_AND_FILES,
    (PLUGIN,),
)

# Switching a plugin on or off for everyone, checked at the plugin scope of the plugin's name.
PLUGIN_MANAGE = Permission.create(
    "plugin.manage",
    gettext_noop("Switch plugins on or off"),
    gettext_noop("Turn a plugin on or off for every user, which hides it and refuses its requests."),
    _PLUGINS_AND_FILES,
    (PLUGIN,),
)

# Uploading files, checked at the user scope of the uploader.
FILE_UPLOAD = Permission.create(
    "file.upload",
    gettext_noop("Upload files"),
    gettext_noop("Upload files to read in conversations."),
    _PLUGINS_AND_FILES,
    (USER,),
)
