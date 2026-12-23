"""Permissions API router: assignable-permission listing, the self permission-check, and the
mounted sub-routers.

The router is mounted at ``/permissions``. The permission vocabulary is read here (``GET
/permissions``), each permission with what it is for; ``POST /permissions/can/batch`` answers
whether the current user holds each of a list of permissions; role management lives under
``/permissions/roles`` via the role sub-router, group management under ``/permissions/groups`` via
the group sub-router, the users and groups holding a role under
``/permissions/roles/{role_id}/assignments/users`` and ``.../assignments/groups`` via the
role-assignment router, and the role assignments across roles under ``/permissions/assignments`` via
the assignment sub-router.
"""

from collections import defaultdict
from typing import Annotated

from fastapi import APIRouter, Body, Depends
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.constants import MAX_PERMISSION_CHECKS
from sparkth.api.v1.permissions.routes import assignments, groups, role_assignments, roles
from sparkth.api.v1.permissions.schemas import PermissionCheck, PermissionCheckResult, PermissionResponse
from sparkth.lib.auth import get_current_user
from sparkth.lib.db import get_async_session
from sparkth.lib.i18n import gettext
from sparkth.lib.models import User
from sparkth.lib.permissions import (
    PERMISSION_READ,
    Permission,
    PermissionCheckQuery,
    batched_can,
    get_permission,
    get_permission_scope,
    get_permission_scope_objects,
)
from sparkth.lib.permissions.hooks import PERMISSIONS
from sparkth.lib.permissions.scopes import GLOBAL, PermissionScope

router = APIRouter()


def _build_permission_response(permission: Permission) -> PermissionResponse:
    """Describe ``permission`` in the request's language."""
    return PermissionResponse(
        name=permission.name,
        label=gettext(permission.label),
        description=gettext(permission.description),
        category=gettext(permission.category),
        risks=list(permission.risks),
        requires=[required.name for required in permission.requires],
        scopes=sorted(scope.name for scope in permission.grantable_scopes),
    )


@router.get(
    "",
    response_model=list[PermissionResponse],
    dependencies=[Depends(PERMISSION_READ.require(GLOBAL))],
)
async def list_permissions() -> list[PermissionResponse]:
    """List the permissions a role can hold, each with its label, description, category, risks, the
    permissions it needs and the scopes it can be granted at, in the request's language."""
    return [_build_permission_response(permission) for permission in PERMISSIONS.iter_values()]


async def _get_permission_check_queries(
    checks: list[PermissionCheck], session: AsyncSession
) -> list[PermissionCheckQuery]:
    """Build the permission check query for each check, with the scope path of the object it names.

    Every permission and scope name is looked up before anything is read from the database, so one unknown
    name rejects the whole list. The scope path of a query depends on what its check names:

    - A check that names no object gets no path.
    - A check whose object is stored, in a scope that has a table model, gets the path stored for the object.
    - A check whose object is not stored gets a path of one segment, made of the scope and the id.
    - A check that names an object of a scope with no table model, or with no ancestor object, also gets a
      path of one segment.

    Args:
        checks: The checks to answer, in request order.
        session: The database session to read through.

    Returns:
        One query for each check, in the same order.

    Raises:
        PermissionNotFound: A check names a permission that is not registered.
        PermissionScopeNotFound: A check names a scope that is not registered.
        InvalidScopeObjectId: A scope object id contains a ``/``.
    """
    resolved = [(get_permission(check.permission), get_permission_scope(check.scope)) for check in checks]
    object_ids_by_scope: dict[PermissionScope, list[str]] = defaultdict(list)
    for check, (_, permission_scope) in zip(checks, resolved, strict=True):
        if check.scope_object_id is not None:
            object_ids_by_scope[permission_scope].append(check.scope_object_id)
    scope_paths: dict[tuple[PermissionScope, str], str] = {}
    for permission_scope, object_ids in object_ids_by_scope.items():
        for found in await get_permission_scope_objects(permission_scope, object_ids, session):
            scope_paths[permission_scope, found.scope_object_id] = found.path
    return [
        PermissionCheckQuery(
            permission,
            permission_scope,
            None if check.scope_object_id is None else scope_paths[permission_scope, check.scope_object_id],
        )
        for check, (permission, permission_scope) in zip(checks, resolved, strict=True)
    ]


@router.post("/can/batch", response_model=list[PermissionCheckResult])
async def answer_permission_checks(
    checks: Annotated[list[PermissionCheck], Body(max_length=MAX_PERMISSION_CHECKS)],
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> list[PermissionCheckResult]:
    """Return, in request order, each check with whether the current user holds its permission at its scope.

    A self-check any authenticated user may call about their own role assignments, for a capped number of
    checks per request. It is not a security boundary, because endpoints enforce their own permissions. It
    lets a client gate UI precisely. Every permission and scope name is looked up before any check is
    answered.

    - With ``scope_object_id``, an object-bearing scope answers whether the user holds the
      permission at that one object.
    - Without ``scope_object_id`` an object-bearing scope answers whether the user holds the
      permission at any of its objects, at any object of an ancestor scope, or at an objectless
      ancestor scope.
    - An objectless scope answers for the scope itself.
    - Raises PermissionNotFound, answering no check, when a check names a permission that is not registered.
    - Raises PermissionScopeNotFound, answering no check, when a check names a scope that is not registered.
    - Raises InvalidScopeObjectId, answering no check, when a scope object id contains a ``/``.
    """
    answers = await batched_can(current_user, await _get_permission_check_queries(checks, session), session)
    return [
        PermissionCheckResult(**check.model_dump(), allowed=allowed)
        for check, allowed in zip(checks, answers, strict=True)
    ]


router.include_router(roles.router, prefix="/roles")
router.include_router(role_assignments.router, prefix="/roles")
router.include_router(groups.router, prefix="/groups")
router.include_router(assignments.router, prefix="/assignments")
