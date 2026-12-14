"""The object of a permission scope and its scope path."""

from dataclasses import dataclass

from sparkth.core.permissions.constants import SCOPE_PATH_SEPARATOR, SCOPE_SEGMENT_SEPARATOR
from sparkth.core.permissions.exceptions import InvalidScopeObjectId
from sparkth.core.permissions.scopes import PermissionScope


@dataclass(frozen=True)
class PermissionScopeObject:
    """One object of a permission scope, named by its id.

    Attributes:
        permission_scope: The scope the object belongs to.
        scope_object_id: The id of the object, as it was given.
        parent_path: The scope path of the object's parent, or ``None`` for an object with no parent.
    """

    permission_scope: PermissionScope
    scope_object_id: str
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
        """The scope path of the object: the parent path, then one segment made of the scope and the id.

        - With no parent path, the path is the segment alone: ``course:99``.
        - With a parent path, the segment follows it: ``org:5/course:99``.
        """
        segment = f"{self.permission_scope.name}{SCOPE_SEGMENT_SEPARATOR}{self.scope_object_id}"
        return segment if self.parent_path is None else f"{self.parent_path}{SCOPE_PATH_SEPARATOR}{segment}"
