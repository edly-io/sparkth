"""Resolve the stored scope paths of scope objects.

A permission check on an object runs at the object's stored path, so a grant held at any of its
ancestors counts. Resolving a scope and its ids to those paths is done here, in one place.
"""

from collections.abc import Iterable

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.scopes import PermissionScope, build_scope_path
from sparkth.core.permissions.scopes.mixins import SCOPE_OBJECT_MODELS, ScopeObjectMixin, parse_scope_ids


async def get_scope_records(
    model: type[ScopeObjectMixin], values: list[object], session: AsyncSession
) -> dict[object, ScopeObjectMixin]:
    """Load the records of a scope object model whose scope id column holds one of the values, in one query.

    Args:
        model: The table model of the scope
        values: Values of the scope id column, already converted to its Python type
        session: The database session

    Returns:
        Each stored record, keyed by the value of its scope id column. A value that names no record is left out.
    """
    if not values:
        return {}
    column = getattr(model, model.scope_id_field)
    records = await session.exec(select(model).where(col(column).in_(values)))
    return {getattr(record, model.scope_id_field): record for record in records}


async def get_scope_paths(
    permission_scope: PermissionScope, scope_object_ids: Iterable[str], session: AsyncSession
) -> dict[str, str]:
    """Resolve scope object ids to the scope paths a permission check runs at.

    An id whose record is stored gets the record's own path, with its ancestors. Any other id gets the
    one-segment path of the id. An id in another spelling of the same value (``07`` for ``7``, an
    upper-case UUID) gets the path of the same record. The ids of a scope with no model are not looked up.

    Args:
        permission_scope: The scope the ids belong to
        scope_object_ids: The scope object ids to resolve
        session: The database session

    Returns:
        One path per requested id, keyed by the id

    Raises:
        InvalidScopeObjectId: An id contains a ``/``
    """
    ids = list(scope_object_ids)
    paths = {scope_id: build_scope_path(permission_scope, scope_id) for scope_id in ids}
    model = SCOPE_OBJECT_MODELS.get(permission_scope.name)
    if model is None:
        return paths
    parsed = parse_scope_ids(model, ids)
    records = await get_scope_records(model, list(parsed.values()), session)
    for scope_id, value in parsed.items():
        record = records.get(value)
        if record is not None:
            paths[scope_id] = record.scope_path
    return paths
