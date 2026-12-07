"""Model mixins for the objects a permission scope names.

``ScopeObjectMixin`` gives a table model the scope it belongs to and the path of the object,
which a permission check uses to find the grants that cover it. Every table model that adopts it is
registered under its scope's name, so the model of a scope can be found from the scope alone.
"""

from collections.abc import Iterable
from typing import ClassVar

from sqlalchemy import BigInteger, Integer, SmallInteger, event
from sqlalchemy.orm import Mapper
from sqlalchemy.types import TypeEngine
from sqlmodel import Field, SQLModel

from sparkth.core.permissions.scopes import PermissionScope, build_scope_path
from sparkth.lib.hooks import KeyedItemHook


class ScopeObjectMixin(SQLModel):
    """Mixin for a table model that is an object of a permission scope.

    The adopting model sets the class-level ``scope`` and stores ``parent_scope_path``, the
    materialized path of the object's parent (``None`` for a root-level object). ``scope_path``
    adds the object's own segment, so a role granted at any ancestor object authorizes the object
    and the stored path never holds the object's own id, which is unknown until it is inserted.
    ``scope_id`` is always the string form of the attribute named by ``scope_id_field`` (``id`` by
    default); a table model names another attribute there and cannot override ``scope_id``.
    """

    scope: ClassVar[PermissionScope]
    scope_id_field: ClassVar[str] = "id"
    parent_scope_path: str | None = Field(default=None, index=True)

    @property
    def scope_id(self) -> str:
        """The object's scope id as a string."""
        return str(getattr(self, self.scope_id_field))

    @property
    def scope_path(self) -> str:
        """The materialized path of the object: its parent's path, then its own segment.

        Only meaningful once the object has an id.
        """
        return build_scope_path(self.scope, self.scope_id, self.parent_scope_path)


SCOPE_OBJECT_MODELS: KeyedItemHook[str, type[ScopeObjectMixin]] = KeyedItemHook(lambda model: model.scope.name)


# Registers each table model under its scope, so core can load the records of a scope from the scope and an id.
@event.listens_for(ScopeObjectMixin, "instrument_class", propagate=True)
def register_scope_object_model(_mapper: Mapper[ScopeObjectMixin], model: type[ScopeObjectMixin]) -> None:
    """Register a table model of a scope under the scope's name when the model is defined.

    Args:
        _mapper: The mapper of the model, unused
        model: The table model that adopts the mixin

    Raises:
        ValueError: The model overrides ``scope_id``, or a different model is already registered for its scope
    """
    if model.scope_id is not ScopeObjectMixin.scope_id:
        raise ValueError(f"{model.__name__} must name its scope id attribute in scope_id_field, not override scope_id")
    SCOPE_OBJECT_MODELS.add_item(model)


def fits_integer_column(value: object, column_type: TypeEngine[object]) -> bool:
    """Tell whether a value can be stored in a column of the given type.

    Only integer columns have a range; a value of any other type always fits.

    Args:
        value: The converted scope id
        column_type: The type of the scope id column

    Returns:
        False for an integer outside the signed range of an integer column, True otherwise
    """
    if not isinstance(value, int) or not isinstance(column_type, Integer):
        return True
    if isinstance(column_type, BigInteger):
        bits = 64
    elif isinstance(column_type, SmallInteger):
        bits = 16
    else:
        bits = 32
    limit = 1 << (bits - 1)
    return -limit <= value < limit


def parse_scope_ids(model: type[ScopeObjectMixin], scope_ids: Iterable[str]) -> dict[str, object]:
    """Convert scope ids to the Python type of the model's scope id column, dropping those that do not fit.

    An id is dropped when it does not convert or when it is an integer outside the range of the column.
    Every spelling that converts is kept, so ``07`` and ``7`` both map to the value 7.

    Args:
        model: The table model whose scope id column sets the type
        scope_ids: Scope ids as they appear in a scope path

    Returns:
        Each id that is kept, mapped to its converted value
    """
    column_type = getattr(model, model.scope_id_field).type
    parsed: dict[str, object] = {}
    for scope_id in scope_ids:
        try:
            value = column_type.python_type(scope_id)
        except ValueError:
            continue
        if fits_integer_column(value, column_type):
            parsed[scope_id] = value
    return parsed
