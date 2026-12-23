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
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.i18n import gettext_noop
from sparkth.core.models.user import User
from sparkth.core.permissions.dependencies import (
    ScopeObjectDependency,
    ScopePathDependency,
    create_fixed_id_dependency,
    create_object_dependency,
    create_path_param_dependency,
    get_objectless_scope_path,
)
from sparkth.core.permissions.engine import can, get_accessible_scope_role_assignments
from sparkth.core.permissions.enums import PermissionRisk
from sparkth.core.permissions.exceptions import PermissionNotFound
from sparkth.core.permissions.scopes import (
    GLOBAL,
    GROUP,
    PLUGIN,
    ROLE,
    USER,
    WHITELIST,
    ObjectlessPermissionScope,
    PermissionScope,
)
from sparkth.core.permissions.scopes.objects import PermissionScopeObject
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
        self, scope: PermissionScope, scope_path_dependency: ScopePathDependency
    ) -> Callable[..., Awaitable[User]]:
        """Build the FastAPI dependency that enforces this permission at ``scope``.

        The check runs at the scope path ``scope_path_dependency`` gives. The sub-dependencies resolve in
        the order user, session, scope path, so an unauthenticated request is refused with 401 before any
        object lookup runs. A refusal is recorded as a ``permission.denied`` audit event in its own
        transaction, then raises 403. The write is fail-closed: if it fails, the request fails instead.

        Args:
            scope: The scope to check at.
            scope_path_dependency: The FastAPI dependency that gives the scope path to check.

        Returns:
            A FastAPI dependency that gives the authenticated user when the check passes.
        """

        async def dependency(
            current_user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_async_session),
            scope_path: str | None = Depends(scope_path_dependency),
        ) -> User:
            if not await can(current_user, self, scope, scope_path, session):
                await self._deny(scope, scope_path)
            return current_user

        return dependency

    def require(self, at: PermissionScope) -> Callable[..., Awaitable[User]]:
        """Return a FastAPI dependency enforcing this permission at an objectless scope.

        Args:
            at: The declared objectless scope object the permission must be granted at, e.g. ``GLOBAL``.

        Returns:
            A FastAPI dependency that gives the authenticated user when the check passes.

        Raises:
            ValueError: The scope is object-bearing. Raised at route definition.
        """
        scope = at
        if not isinstance(scope, ObjectlessPermissionScope):
            raise ValueError(f"Scope {scope.name!r} is object-bearing; name its object with require_for_object()")
        return self._require_permission(scope, get_objectless_scope_path)

    def require_for_object(
        self,
        at: PermissionScope,
        *,
        object_id: str | None = None,
        path_param: str | None = None,
        dependency: ScopeObjectDependency | None = None,
    ) -> Callable[..., Awaitable[User]]:
        """Return a FastAPI dependency enforcing this permission at one object of an object-bearing scope.

        The route names the object through exactly one of ``object_id``, ``path_param`` or ``dependency``.
        A ``path_param`` the route does not have fails the request as a wiring error, never as a 403, and
        a ``dependency`` runs after authentication, before the check. The path the check runs at depends on
        what it names:

        - An id of a stored object, in a scope that has a table model, is checked at the path stored
          for the object, so a role assigned at an ancestor object authorizes it too.
        - An id with no stored object is checked at a path of one segment.
        - Every id of a scope that has no table model, or no ancestor object, is checked at a path of
          one segment too.
        - A record is checked at its own ``path``, with no lookup, so a role assigned at an
          ancestor object authorizes it too.
        - ``None`` is checked at the scope itself, so a caller holding the permission only at objects
          is refused with 403 and cannot tell a missing object from one they may not access. The route
          then raises its own not-found after the check passes.

        Args:
            at: The object-bearing scope the permission must be granted at.
            object_id: The fixed id every request is checked at.
            path_param: The name of the route's path parameter that holds the object's id.
            dependency: An async FastAPI dependency that returns the id, the record or ``None``.

        Returns:
            A FastAPI dependency that gives the authenticated user when the check passes.

        Raises:
            ValueError: The scope is objectless, or the object is not named exactly once. Raised at route definition.
        """
        scope = at
        if isinstance(scope, ObjectlessPermissionScope):
            raise ValueError(f"Scope {scope.name!r} is objectless and names no object; use require()")
        if sum(argument is not None for argument in (object_id, path_param, dependency)) != 1:
            raise ValueError("Give exactly one of object_id, path_param or dependency")
        if object_id is not None:
            scope_path_dependency = create_fixed_id_dependency(scope, object_id)
        elif path_param is not None:
            scope_path_dependency = create_path_param_dependency(scope, path_param)
        elif dependency is not None:
            scope_path_dependency = create_object_dependency(scope, dependency)
        return self._require_permission(scope, scope_path_dependency)

    def require_for_any_object(
        self, at: PermissionScope
    ) -> Callable[..., Awaitable[set[PermissionScopeObject] | None]]:
        """Return a FastAPI dependency for a route that names no object, such as a list route.

        The dependency tells the route where the caller holds this permission, and the route narrows its
        own query with it. What the dependency gives depends on where the permission is held:

        - At an objectless ancestor scope: ``None``, because every object is covered.
        - At objects of the scope, or at ancestor objects: the scope objects the role assignments are held
          at.
        - Nowhere: the caller is refused with 403, and a ``permission.denied`` audit event is recorded. The
          route never receives an empty set.

        Args:
            at: The scope whose objects the route lists.

        Returns:
            The dependency for the route to declare.

        Raises:
            ValueError: The scope is objectless, so it names no objects to list. Raised at route definition.
        """
        scope = at
        if isinstance(scope, ObjectlessPermissionScope):
            raise ValueError(f"Scope {scope.name!r} is objectless and names no objects to list")

        async def dependency(
            current_user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_async_session),
        ) -> set[PermissionScopeObject] | None:
            role_assignments = await get_accessible_scope_role_assignments(current_user, self, scope, session)
            if role_assignments is not None and not role_assignments:
                await self._deny(scope, None)
            return role_assignments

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
    (USER,),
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
