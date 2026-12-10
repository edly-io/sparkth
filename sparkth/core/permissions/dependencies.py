"""Helpers for the scope objects a permission check or a grant names.

One helper builds the FastAPI dependency that gives a route the scope path to check. The path comes
from a path parameter, a fixed id, or an async dependency that returns an id or a record. An
objectless scope has no path. An id is looked up when its scope has a table model, so the check
runs at the path stored for the record and a grant at an ancestor object counts. Any other id gets
a path of one segment. A record the route already loaded is checked at its own path, with no
lookup. ``object_id_str_to_int`` converts the string object ids of grants to the integer ids of the
objects they name. One dependency names the ``user`` scope object a list route is checked at: the
listed owner.
"""

from collections.abc import Awaitable, Callable
from typing import cast

from fastapi import Depends, Query, Request
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.core.permissions.scopes import PermissionScope
from sparkth.core.permissions.scopes.mixins import ScopeObjectMixin
from sparkth.core.permissions.scopes.paths import get_scope_paths
from sparkth.lib.auth import get_current_user
from sparkth.lib.db import get_async_session
from sparkth.lib.log import get_logger

logger = get_logger(__name__)

_ScopePathDependency = Callable[..., Awaitable[str | None]]
"""A FastAPI dependency yielding the checked object's scope path, or ``None`` for an objectless scope."""


async def _resolve_objectless_scope_path() -> None:
    """The scope path dependency of an objectless scope: no object, so no path."""
    return None


def _build_path_param_dependency(permission_scope: PermissionScope, scope_param: str) -> _ScopePathDependency:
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
        [scope_object_path] = await get_scope_paths(permission_scope, [object_id], session)
        return scope_object_path.scope_path

    return resolve_scope_path


def _build_fixed_id_dependency(permission_scope: PermissionScope, object_id: str) -> _ScopePathDependency:
    """Build the dependency that gives the scope path of the object a fixed id names.

    Args:
        permission_scope: The scope the object belongs to.
        object_id: The id of the object every request is checked at.

    Returns:
        A FastAPI dependency that gives the scope path to check.
    """

    async def resolve_scope_path(session: AsyncSession = Depends(get_async_session)) -> str:
        [scope_object_path] = await get_scope_paths(permission_scope, [object_id], session)
        return scope_object_path.scope_path

    return resolve_scope_path


def _build_object_dependency(
    permission_scope: PermissionScope, object_id: Callable[..., Awaitable[str | int | ScopeObjectMixin | None]]
) -> _ScopePathDependency:
    """Build the dependency that gives the scope path of what another dependency returns.

    An id gets the path stored for its record when the scope has a table model, and a path of one segment
    otherwise. A record gives its own path. ``None`` means the object is missing: it has no path, so the
    check runs at the scope itself.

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
            [scope_object_path] = await get_scope_paths(permission_scope, [str(resolved)], session)
            return scope_object_path.scope_path
        return resolved.scope_path

    return resolve_scope_path


def build_scope_path_dependency(
    permission_scope: PermissionScope,
    scope_param: str | None,
    scope_object_id: str | Callable[..., Awaitable[str | int | ScopeObjectMixin | None]] | None,
) -> _ScopePathDependency:
    """Build the dependency that gives the scope path a route's permission check runs at.

    A route names its object through ``scope_param`` or ``scope_object_id`` and leaves the other ``None``.
    An id gets the path stored for its record when the scope has a table model, so a grant at an ancestor
    object counts. A loaded record gives its own path. An objectless scope has no object: both are
    ``None``, and so is the path.

    Args:
        permission_scope: The scope to check at.
        scope_param: The name of the path parameter that holds the object's id.
        scope_object_id: A fixed id, or an async dependency that returns the id or the record.

    Returns:
        A FastAPI dependency that gives the scope path to check.
    """
    if scope_param is not None:
        return _build_path_param_dependency(permission_scope, scope_param)
    if isinstance(scope_object_id, str):
        return _build_fixed_id_dependency(permission_scope, scope_object_id)
    if scope_object_id is not None:
        return _build_object_dependency(permission_scope, scope_object_id)
    return _resolve_objectless_scope_path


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
