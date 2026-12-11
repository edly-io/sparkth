"""Helpers for the scope objects a permission check or a grant names.

One helper builds the FastAPI dependency that gives a route the scope path to check. A route names
the object by an id, which comes from a path parameter, a fixed value or an async dependency, or by a
record it already loaded. The path depends on which:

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

_ScopePathDependency = Callable[..., Awaitable[str | None] | None]
"""A FastAPI dependency yielding the checked object's scope path, or ``None`` for an objectless scope."""


def _get_path_param_dependency(permission_scope: PermissionScope, scope_param: str) -> _ScopePathDependency:
    """Build the dependency that gives the scope path of the object a route's path parameter names.

    The dependency raises RuntimeError when the route has no path parameter of that name.

    Args:
        permission_scope: The scope the object belongs to.
        scope_param: The name of the path parameter that holds the object's id.

    Returns:
        A FastAPI dependency that gives the scope path to check.
    """

    async def resolve_scope_path(request: Request, session: AsyncSession = Depends(get_async_session)) -> str:
        if scope_param not in request.path_params:
            logger.error(
                "Permission dependency misconfigured: scope_param %r is not among the route's path params %s",
                scope_param,
                list(request.path_params),
            )
            raise RuntimeError("Permission scope is misconfigured")
        object_id = str(request.path_params[scope_param])
        [scope_object] = await get_permission_scope_objects(permission_scope, [object_id], session)
        return scope_object.scope_path

    return resolve_scope_path


def _get_fixed_id_dependency(permission_scope: PermissionScope, object_id: str) -> _ScopePathDependency:
    """Build the dependency that gives the scope path of the object a fixed id names.

    Args:
        permission_scope: The scope the object belongs to.
        object_id: The id of the object every request is checked at.

    Returns:
        A FastAPI dependency that gives the scope path to check.
    """

    async def resolve_scope_path(session: AsyncSession = Depends(get_async_session)) -> str:
        [scope_object] = await get_permission_scope_objects(permission_scope, [object_id], session)
        return scope_object.scope_path

    return resolve_scope_path


def _get_object_dependency(
    permission_scope: PermissionScope, object_id: Callable[..., Awaitable[str | int | ScopeObjectMixin | None]]
) -> _ScopePathDependency:
    """Build the dependency that gives the scope path of what another dependency returns.

    The path depends on what that dependency returns:

    - An id of a stored object, in a scope that has a table model, gives the path stored for the object.
    - An id with no stored object gives a path of one segment.
    - Every id of a scope that has no table model, or no ancestor object, gives a path of one segment too.
    - A record gives its own path.
    - ``None`` means the object is missing. It has no path, so the check runs at the scope itself.

    Args:
        permission_scope: The scope the object belongs to.
        object_id: An async dependency that returns an id, a record or ``None``.

    Returns:
        A FastAPI dependency that gives the scope path to check. It gives ``None`` for a missing object.
    """

    async def resolve_scope_path(
        resolved: str | int | ScopeObjectMixin | None = Depends(object_id),
        session: AsyncSession = Depends(get_async_session),
    ) -> str | None:
        if resolved is None:
            return None
        if isinstance(resolved, (str, int)):
            [scope_object] = await get_permission_scope_objects(permission_scope, [str(resolved)], session)
            return scope_object.scope_path
        return resolved.scope_path

    return resolve_scope_path


def get_scope_path_dependency(
    permission_scope: PermissionScope,
    scope_param: str | None,
    scope_object_id: str | Callable[..., Awaitable[str | int | ScopeObjectMixin | None]] | None,
) -> _ScopePathDependency:
    """Build the dependency that gives the scope path a route's permission check runs at.

    A route names its object through ``scope_param`` or ``scope_object_id`` and leaves the other ``None``.
    The path depends on what the route gives:

    - An id of a stored object, in a scope that has a table model, gets the path stored for the object, so
      a role assignment at an ancestor object counts.
    - An id with no stored object gets a path of one segment.
    - Every id of a scope that has no table model, or no ancestor object, gets a path of one segment too.
    - A loaded record gives its own path.
    - A dependency that returns ``None`` means the object is missing. It has no path, so the check runs at
      the scope itself.
    - An objectless scope has no object: both arguments are ``None``, and so is the path.

    Args:
        permission_scope: The scope to check at.
        scope_param: The name of the path parameter that holds the object's id.
        scope_object_id: A fixed id, or an async dependency that returns the id, the record or ``None``.

    Returns:
        A FastAPI dependency that gives the scope path to check, or ``None`` when the check has no path.
    """
    if scope_param is not None:
        return _get_path_param_dependency(permission_scope, scope_param)
    if isinstance(scope_object_id, str):
        return _get_fixed_id_dependency(permission_scope, scope_object_id)
    if scope_object_id is not None:
        return _get_object_dependency(permission_scope, scope_object_id)
    # An objectless scope has no object, so the check has no path to run at.
    return lambda: None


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
