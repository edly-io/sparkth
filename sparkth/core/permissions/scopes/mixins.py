"""Model mixins for the objects a permission scope names.

A table model that adopts the mixin here gets a scope and a path. A permission check uses the path
to find the role assignments that cover a record. Each such model is registered under the name of its scope,
so the model of a scope can be looked up by that name.
"""

import logging
from collections.abc import Iterable
from typing import ClassVar

from sqlalchemy import event
from sqlalchemy.orm import Mapper
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, SQLModel

from sparkth.core.permissions.scopes import PermissionScope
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
