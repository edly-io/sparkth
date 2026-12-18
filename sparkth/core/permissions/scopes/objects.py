"""Find the objects of a permission scope.

An object is found from its scope and its id. It holds what is stored under the id and gives its scope path.
A set of such objects also gives their ids, and the query condition that matches the records they cover.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import ColumnElement, false, func, literal, or_
from sqlalchemy.orm import Mapped
from sqlalchemy.types import TypeDecorator
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.constants import SCOPE_PATH_SEPARATOR
from sparkth.core.permissions.exceptions import InvalidScopeObjectId
from sparkth.core.permissions.scopes import PermissionScope, get_scope_path
from sparkth.core.permissions.scopes.mixins import SCOPE_OBJECT_MODELS, ScopeObjectMixin
from sparkth.lib.log import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class PermissionScopeObject:
    """One object of a permission scope, named by its id.

    Attributes:
        permission_scope: The scope the object belongs to.
        scope_object_id: The id of the object, as it was given.
        scope_object: The object stored under that id. ``None`` when nothing is stored, and for every id of a
            scope with no ancestor object, whose objects are not read.
        parent_path: The scope path of the object's parent, or ``None`` for an object with no parent. It is
            used only when no stored object is held.
    """

    permission_scope: PermissionScope
    scope_object_id: str
    scope_object: ScopeObjectMixin | None = None
    parent_path: str | None = None

    def __post_init__(self) -> None:
        """Reject an id that would add ancestor segments to the path.

        Raises:
            InvalidScopeObjectId: The id contains a ``/``.
        """
        if SCOPE_PATH_SEPARATOR in self.scope_object_id:
            raise InvalidScopeObjectId(self.permission_scope.name, self.scope_object_id)

    @property
    def path(self) -> str:
        """The scope path of the object.

        - A stored object gives its own path, which includes its ancestor objects: ``org:5/course:42``.
        - With nothing stored, the path is the parent path, then one segment made of the scope and the id:
          ``org:5/course:99``, or ``course:99`` with no parent path.
        """
        if self.scope_object is not None:
            return self.scope_object.path
        return get_scope_path(self.permission_scope.name, self.scope_object_id, self.parent_path)


def get_scope_object_ids(scope_objects: Iterable[PermissionScopeObject] | None) -> set[str] | None:
    """Get the object ids that a set of scope objects names.

    A scope object of an ancestor scope gives its id too. So the ids name the objects of one scope only when
    that scope has no ancestor object, as a role or a group has none.

    Args:
        scope_objects: The scope objects, or ``None`` when every object is meant.

    Returns:
        The object ids, or ``None`` when every object is meant.
    """
    if scope_objects is None:
        return None
    return {scope_object.scope_object_id for scope_object in scope_objects}


def parse_scope_ids(model: type[ScopeObjectMixin], scope_ids: Iterable[str]) -> dict[str, object]:
    """Convert scope ids to the type of the column that holds the model's scope ids.

    - An id that converts is kept, in every spelling: ``07`` and ``7`` both give the value 7.
    - An id that does not convert is left out.

    Args:
        model: The table model whose scope id column sets the type.
        scope_ids: The ids to convert, as they are written in a scope path.

    Returns:
        Each id that converts, with its converted value.
    """
    column_type = getattr(model, model.scope_id_field_name).type
    # A wrapped column type, such as the one a str field gets, has no Python type of its own.
    if isinstance(column_type, TypeDecorator):
        column_type = column_type.impl_instance
    parsed: dict[str, object] = {}
    for scope_id in scope_ids:
        try:
            parsed[scope_id] = column_type.python_type(scope_id)
        except ValueError:
            logger.warning("Skipped scope object id %r: it is not a valid id of %s", scope_id, model.__name__)
    return parsed


async def get_permission_scope_objects(
    permission_scope: PermissionScope, scope_object_ids: Iterable[str], session: AsyncSession
) -> list[PermissionScopeObject]:
    """Get the objects of a scope that a set of ids names, in one query.

    What an id gets depends on what is stored:

    - An id of a stored object gets that object.
    - An id with nothing stored gets no stored object.
    - Every id of a scope that has no table model gets no stored object. Nothing is read from the database
      for such a scope.
    - Every id of a scope with no ancestor object gets no stored object either, because its path is always
      one segment. Nothing is read from the database for such a scope.

    Two spellings of one value, such as ``07`` and ``7`` or an upper-case UUID, get the same stored object
    when the objects are read.

    Args:
        permission_scope: The scope the ids belong to.
        scope_object_ids: The ids to look for, as they are written in a scope path.
        session: The database session to read through.

    Returns:
        One entry for each distinct id, in the order the ids were given.

    Raises:
        InvalidScopeObjectId: An id contains a ``/``.
    """
    scope_ids = list(dict.fromkeys(scope_object_ids))
    model = SCOPE_OBJECT_MODELS.get(permission_scope.name)
    # With no ancestor object, an object's path is its one segment, so nothing is read.
    if model is None or not permission_scope.get_object_bearing_parents():
        return [PermissionScopeObject(permission_scope, scope_id) for scope_id in scope_ids]
    stored_objects: dict[str, ScopeObjectMixin] = {}
    parsed = parse_scope_ids(model, scope_ids)
    if parsed:
        column = getattr(model, model.scope_id_field_name)
        found = await session.exec(select(model).where(col(column).in_(set(parsed.values()))))
        objects_by_value = {getattr(scope_object, model.scope_id_field_name): scope_object for scope_object in found}
        stored_objects = {
            scope_id: objects_by_value[value] for scope_id, value in parsed.items() if value in objects_by_value
        }
    return [PermissionScopeObject(permission_scope, scope_id, stored_objects.get(scope_id)) for scope_id in scope_ids]


def get_accessible_scope_object_filter(
    model: type[ScopeObjectMixin], scope_objects: Iterable[PermissionScopeObject]
) -> ColumnElement[bool]:
    """Build the query condition that matches the records of a model that a set of scope objects covers.

    Each scope object is one that a role assignment is held at. What it matches depends on its scope:

    - An object of the model's own scope matches the record with that id. The id must convert to the type
      of the scope id column and be written the way the value is stored: ``7`` matches, ``07`` does not.
    - An object of another scope, such as an ancestor, matches every record whose stored parent path holds
      that scope name and id as a whole segment, compared by exact text.

    Args:
        model: The table model whose records are matched.
        scope_objects: The scope objects the role assignments are held at.

    Returns:
        A condition on the model's table. It matches nothing when no scope object gives a condition.

    Raises:
        ValueError: The model overrides ``path``.
    """
    # The condition reads the stored parent path, so it cannot follow a path the model works out itself.
    if model.path is not ScopeObjectMixin.path:
        raise ValueError(f"{model.__name__} overrides path, so its records cannot be matched by path")
    own_ids: list[str] = []
    conditions: list[ColumnElement[bool]] = []
    for scope_object in scope_objects:
        scope_name = scope_object.permission_scope.name
        if scope_name == model.scope.name:
            own_ids.append(scope_object.scope_object_id)
        else:
            # The object's own segment, without its ancestors: a record may store it anywhere in its parent path.
            segment = get_scope_path(scope_name, scope_object.scope_object_id)
            conditions.append(get_scope_segment_filter(col(model.parent_scope_path), segment))
    if own_ids:
        canonical = [value for scope_id, value in parse_scope_ids(model, own_ids).items() if str(value) == scope_id]
        conditions.append(getattr(model, model.scope_id_field_name).in_(canonical))
    return or_(*conditions) if conditions else false()


def get_scope_segment_filter(path_column: Mapped[str | None], segment: str) -> ColumnElement[bool]:
    """Build the query condition that a stored path holds a segment as a whole segment.

    The text is compared exactly, so every database gives the same result and no character of the segment
    is special. A missing path never matches.

    Args:
        path_column: The column that stores the path.
        segment: The segment to find: a scope name and an id, joined by the segment separator.

    Returns:
        The condition on the column.
    """
    # Removing the wrapped segment changes the wrapped path only when the path holds the whole segment.
    # LIKE is not used: it ignores case on some databases and treats % and _ as wildcards.
    wrapped = literal(SCOPE_PATH_SEPARATOR) + path_column + SCOPE_PATH_SEPARATOR
    return func.replace(wrapped, f"{SCOPE_PATH_SEPARATOR}{segment}{SCOPE_PATH_SEPARATOR}", "") != wrapped
