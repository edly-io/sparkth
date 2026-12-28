"""Helpers for the scope objects a permission check or a grant names.

The module holds one builder per way a route names its scope object: a path parameter, a fixed id or
an async dependency. Each builder makes the FastAPI dependency that gives the route the scope path to
check, and an objectless scope uses a dependency of its own. The path depends on what the route names:

- An id of a stored object, in a scope that has a table model, gets the path stored for the object, so
  a role assignment at an ancestor object counts.
- An id with no stored object gets a path of one segment.
- Every id of a scope that has no table model, or no ancestor object, gets a path of one segment too.
- A loaded record gives its own path, with no lookup.
- An objectless scope has no object, so it has no path.

Another helper converts the string object ids of role assignments to the integer ids of the objects
they name. One dependency names the ``user`` scope object a list route is checked at: the listed owner.
"""

from collections.abc import Awaitable, Callable
from typing import cast

from fastapi import Depends, Query, Request
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.core.permissions.scopes import PermissionScope
from sparkth.core.permissions.scopes.mixins import ScopeObjectMixin
from sparkth.core.permissions.scopes.objects import get_permission_scope_objects
from sparkth.lib.auth import get_current_user
from sparkth.lib.db import get_async_session
from sparkth.lib.log import get_logger

logger = get_logger(__name__)

ScopePathDependency = Callable[..., Awaitable[str | None]]
"""An async FastAPI dependency giving the checked object's scope path, or ``None`` for an objectless scope or a
missing object."""

ScopeObjectDependency = Callable[..., Awaitable[str | int | ScopeObjectMixin | None]]
"""An async FastAPI dependency returning a scope object's id, its record, or ``None`` when it does not exist."""


def create_path_param_dependency(permission_scope: PermissionScope, path_param: str) -> ScopePathDependency:
    """Create the dependency that gives the scope path of a scope object.

    The dependency raises RuntimeError when the route has no path parameter of that name.

    Args:
        permission_scope: The scope the object belongs to.
        path_param: The name of the path parameter that holds the object's id.

    Returns:
        A FastAPI dependency that gives the scope path to check.
    """

    async def resolve_scope_path(request: Request, session: AsyncSession = Depends(get_async_session)) -> str:
        if path_param not in request.path_params:
            logger.error(
                "Permission dependency misconfigured: path_param %r is not among the route's path params %s",
                path_param,
                list(request.path_params),
            )
            raise RuntimeError("Permission scope is misconfigured")
        object_id = str(request.path_params[path_param])
        [scope_object] = await get_permission_scope_objects(permission_scope, [object_id], session)
        return scope_object.path

    return resolve_scope_path


def create_fixed_id_dependency(permission_scope: PermissionScope, object_id: str) -> ScopePathDependency:
    """Create the dependency that gives the scope path of the object a fixed id names.

    Args:
        permission_scope: The scope the object belongs to.
        object_id: The id of the object every request is checked at.

    Returns:
        A FastAPI dependency that gives the scope path to check.
    """

    async def resolve_scope_path(session: AsyncSession = Depends(get_async_session)) -> str:
        [scope_object] = await get_permission_scope_objects(permission_scope, [object_id], session)
        return scope_object.path

    return resolve_scope_path


def create_object_dependency(
    permission_scope: PermissionScope, dependency: ScopeObjectDependency
) -> ScopePathDependency:
    """Create the dependency that gives the scope path of what another dependency returns.

    The path depends on what that dependency returns:

    - An id of a stored object, in a scope that has a table model, gives the path stored for the object.
    - An id with no stored object gives a path of one segment.
    - Every id of a scope that has no table model, or no ancestor object, gives a path of one segment too.
    - A record gives its own path.
    - ``None`` means the object is missing. It has no path, so the check runs at the scope itself.

    Args:
        permission_scope: The scope the object belongs to.
        dependency: An async dependency that returns an id, a record or ``None``.

    Returns:
        A FastAPI dependency that gives the scope path to check. It gives ``None`` for a missing object.
    """

    async def resolve_scope_path(
        resolved: str | int | ScopeObjectMixin | None = Depends(dependency),
        session: AsyncSession = Depends(get_async_session),
    ) -> str | None:
        if resolved is None:
            return None
        if isinstance(resolved, (str, int)):
            [scope_object] = await get_permission_scope_objects(permission_scope, [str(resolved)], session)
            return scope_object.path
        return resolved.path

    return resolve_scope_path


async def get_objectless_scope_path() -> None:
    """Give the scope path of an objectless scope's check: there is none, as the scope has no object.

    Returns:
        ``None``, so the check runs at the scope itself.
    """
    return None


def object_id_str_to_int(ids: set[str] | None) -> set[int] | None:
    """Return the integer ids among ``ids``, the string object ids of scope grants; ``None`` stays ``None``.

    An id that is not a plain integer names no object here, so it is skipped with a warning.
    """
    if ids is None:
        return None
    object_ids: set[int] = set()
    for object_id in ids:
        if object_id.isascii() and object_id.isdigit():
            object_ids.add(int(object_id))
        else:
            logger.warning("Skipped non-numeric scope object id %r", object_id)
    return object_ids


async def get_listed_owner_id(
    owner_id: int | None = Query(None), current_user: User = Depends(get_current_user)
) -> int:
    """Return the object id of the ``user`` scope a list route is checked at: the ``owner_id`` query
    parameter, or the caller's own id when it is absent."""
    return cast(int, current_user.id) if owner_id is None else owner_id
