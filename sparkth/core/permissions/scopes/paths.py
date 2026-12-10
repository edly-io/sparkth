"""Find the scope paths of stored objects.

A permission check on an object runs at the object's path, so a grant held at any object above it
counts. The path of an object is found here from its scope and its id.
"""

from collections.abc import Iterable

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.scopes import PermissionScope, build_scope_path
from sparkth.core.permissions.scopes.mixins import SCOPE_OBJECT_MODELS, ScopeObjectMixin, parse_scope_ids


async def get_scope_records(
    model: type[ScopeObjectMixin], values: list[object], session: AsyncSession
) -> dict[object, ScopeObjectMixin]:
    """Load the records of a model by their scope ids, in one query.

    Args:
        model: The table model of the scope.
        values: The scope ids to look for, already converted to the type of their column.
        session: The database session to read through.

    Returns:
        Each record found, keyed by its scope id as stored. An id with no record is left out.
    """
    if not values:
        return {}
    column = getattr(model, model.scope_id_field_name)
    records = await session.exec(select(model).where(col(column).in_(values)))
    return {getattr(record, model.scope_id_field_name): record for record in records}


async def get_scope_paths(
    permission_scope: PermissionScope, scope_object_ids: Iterable[str], session: AsyncSession
) -> dict[str, str]:
    """Get the scope path a permission check runs at for each object id.

    An id of a stored record gets the record's own path, which includes the objects above it. Any other
    id gets a path of one segment, made of the scope and the id. Two spellings of one value, such as
    ``07`` and ``7`` or an upper-case UUID, get the path of the same record. A scope with no table model
    is not looked up.

    Args:
        permission_scope: The scope the ids belong to.
        scope_object_ids: The ids to get paths for.
        session: The database session to read through.

    Returns:
        One path for each id, keyed by the id as it was given.

    Raises:
        InvalidScopeObjectId: An id contains a ``/``.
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
