"""Find the scope paths of stored objects.

A permission check on an object runs at the object's path, so a role assignment held at an ancestor object
counts. The path of an object is found here from its scope and its id.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.scopes import ObjectlessPermissionScope, PermissionScope, get_scope_path
from sparkth.core.permissions.scopes.mixins import SCOPE_OBJECT_MODELS, ScopeObjectMixin, parse_scope_ids


@dataclass(frozen=True)
class ScopeRecord:
    """A stored record of a scope, with the id it was found by.

    Attributes:
        scope_object_id: The id that was looked up, as it was given.
        record: The record stored under that id.
    """

    scope_object_id: str
    record: ScopeObjectMixin


@dataclass(frozen=True)
class ScopeObjectPath:
    """The scope path a permission check runs at for one object id.

    Attributes:
        scope_object_id: The id of the object, as it was given.
        scope_path: The path to check the object at.
    """

    scope_object_id: str
    scope_path: str


async def get_scope_records(
    model: type[ScopeObjectMixin], scope_object_ids: Iterable[str], session: AsyncSession
) -> list[ScopeRecord]:
    """Load the stored records of a model for a set of object ids, in one query.

    Two spellings of one value, such as ``07`` and ``7``, find the same record.

    Args:
        model: The table model of the scope.
        scope_object_ids: The ids to look for, as they are written in a scope path.
        session: The database session to read through.

    Returns:
        One entry for each id that has a record. An id with no record is left out.
    """
    parsed = parse_scope_ids(model, scope_object_ids)
    if not parsed:
        return []
    column = getattr(model, model.scope_id_field_name)
    records = await session.exec(select(model).where(col(column).in_(set(parsed.values()))))
    records_by_value = {getattr(record, model.scope_id_field_name): record for record in records}
    return [
        ScopeRecord(scope_object_id, records_by_value[value])
        for scope_object_id, value in parsed.items()
        if value in records_by_value
    ]


async def get_scope_paths(
    permission_scope: PermissionScope, scope_object_ids: Iterable[str], session: AsyncSession
) -> list[ScopeObjectPath]:
    """Get the scope path a permission check runs at for each object id.

    The path of an id depends on what is stored:

    - An id of a stored record gets the record's own path, which includes its ancestor objects.
    - An id with no stored record gets a path of one segment, made of the scope and the id.
    - Every id of a scope that has no table model gets a path of one segment too. Nothing is read from
      the database for such a scope.
    - Every id of a scope with no ancestor object gets a path of one segment too, because its records
      have no parent path to add. Nothing is read from the database for such a scope either.

    Two spellings of one value, such as ``07`` and ``7`` or an upper-case UUID, get the path of the same
    record when the records are read.

    Args:
        permission_scope: The scope the ids belong to.
        scope_object_ids: The ids to get paths for.
        session: The database session to read through.

    Returns:
        One entry for each distinct id, in the order the ids were given.

    Raises:
        InvalidScopeObjectId: An id contains a ``/``.
    """
    paths = {scope_id: get_scope_path(permission_scope, scope_id) for scope_id in scope_object_ids}
    model = SCOPE_OBJECT_MODELS.get(permission_scope.name)
    has_ancestor_object = any(
        not isinstance(parent, ObjectlessPermissionScope) for parent in permission_scope.get_parents()
    )
    if model is not None and has_ancestor_object:
        for found in await get_scope_records(model, list(paths), session):
            paths[found.scope_object_id] = found.record.scope_path
    return [ScopeObjectPath(scope_id, scope_path) for scope_id, scope_path in paths.items()]
