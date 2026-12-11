"""Model mixins for the objects a permission scope names.

A table model that adopts the mixin here gets a scope and a path. A permission check uses the path
to find the role assignments that cover a record. Each such model is registered under the name of
its scope, so the model of a scope can be looked up by that name. The mixin also builds the query
condition that matches the records a set of role assignments covers.
"""

import logging
from collections.abc import Iterable
from typing import ClassVar

from sqlalchemy import ColumnElement, event, false, func, literal, or_
from sqlalchemy.orm import Mapped, Mapper
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, SQLModel, col

from sparkth.core.permissions.constants import SCOPE_PATH_SEPARATOR, SCOPE_SEGMENT_SEPARATOR
from sparkth.core.permissions.scopes import PermissionScope, RoleAssignmentScope
from sparkth.lib.hooks import KeyedItemHook

logger = logging.getLogger(__name__)


class ScopeObjectMixin(SQLModel):
    """One object of a permission scope, such as a course or a conversation.

    A table model adopts this so that its records have a place in the scope tree. A role assigned at an
    ancestor object of a record also covers the record. A table model cannot replace ``scope_id`` with its
    own.

    Attributes:
        scope: The scope every record of the model belongs to.
        scope_id_field_name: The name of the attribute that holds a record's id in its scope. It is
            ``id`` unless the model names another.
        parent_scope_path: The path of the record's parent object, or ``None`` for a record at the
            top of the tree.
    """

    scope: ClassVar[PermissionScope]
    scope_id_field_name: ClassVar[str] = "id"
    # The parent's path is stored, not the record's own, because a record has no id until it is inserted.
    parent_scope_path: str | None = Field(default=None, index=True)

    @property
    def scope_id(self) -> str:
        """The record's id in its scope, as a string."""
        return str(getattr(self, self.scope_id_field_name))

    @property
    def path(self) -> str:
        """The materialized path of the object: its parent's path, then its own segment.

        Only meaningful once the object has an id.
        """
        # The scope object module imports this one, so the import waits until the property is read.
        from sparkth.core.permissions.scopes.objects import PermissionScopeObject

        return PermissionScopeObject(self.scope, self.scope_id, parent_path=self.parent_scope_path).path

    @classmethod
    def get_accessible_scope_object_filter(cls, role_assignments: Iterable[RoleAssignmentScope]) -> ColumnElement[bool]:
        """Build the query condition that matches the records a set of role assignments covers.

        Each role assignment is given as the scope object it is held at. What it matches depends on that:

        - A role assignment at the model's own scope matches the record with that id. The id must convert
          to the type of the scope id column and be written the way the value is stored: ``7`` matches,
          ``07`` does not.
        - A role assignment at another scope, such as an ancestor, matches every record whose stored parent
          path holds that scope name and id as a whole segment, compared by exact text.
        - A role assignment whose id holds the path separator matches nothing.

        Args:
            role_assignments: The scope objects the role assignments to match are held at.

        Returns:
            A condition on the model's table. It matches nothing when no role assignment gives a condition.

        Raises:
            ValueError: The model overrides ``path``.
        """
        # The condition reads the stored parent path, so it cannot follow a path the model works out itself.
        if cls.path is not ScopeObjectMixin.path:
            raise ValueError(f"{cls.__name__} overrides path, so its records cannot be matched by path")
        own_ids: list[str] = []
        conditions: list[ColumnElement[bool]] = []
        for role_assignment in role_assignments:
            scope_id = role_assignment.scope_object_id
            if SCOPE_PATH_SEPARATOR in scope_id:
                continue
            if role_assignment.scope_name == cls.scope.name:
                own_ids.append(scope_id)
            else:
                segment = f"{role_assignment.scope_name}{SCOPE_SEGMENT_SEPARATOR}{scope_id}"
                conditions.append(get_scope_segment_filter(col(cls.parent_scope_path), segment))
        if own_ids:
            canonical = [value for scope_id, value in parse_scope_ids(cls, own_ids).items() if str(value) == scope_id]
            conditions.append(getattr(cls, cls.scope_id_field_name).in_(canonical))
        return or_(*conditions) if conditions else false()


# The table model of each scope, keyed by the scope's name, so a record can be loaded from a scope and an id.
SCOPE_OBJECT_MODELS: KeyedItemHook[str, type[ScopeObjectMixin]] = KeyedItemHook(lambda model: model.scope.name)


@event.listens_for(ScopeObjectMixin, "instrument_class", propagate=True)
def register_scope_object_model(_mapper: Mapper[ScopeObjectMixin], model: type[ScopeObjectMixin]) -> None:
    """Register a DB table model of a scope under the scope's name when the model is defined.

    Args:
        _mapper: The model's mapper. It is not used.
        model: The table model to register.

    Raises:
        ValueError: The model overrides ``scope_id``, or its scope already has another model.
    """
    if model.scope_id is not ScopeObjectMixin.scope_id:
        raise ValueError(
            f"{model.__name__} must name its scope id attribute in scope_id_field_name, not override scope_id"
        )
    SCOPE_OBJECT_MODELS.add_item(model)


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
