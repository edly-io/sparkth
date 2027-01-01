"""Enumerations of the permissions package."""

from enum import StrEnum


class PermissionRisk(StrEnum):
    """A reason to think twice before giving someone a permission."""

    # Lets the holder give others access: create roles, change what a role or group grants,
    # or decide who holds a role or belongs to a group.
    DELEGATES_ACCESS = "delegates_access"
    # Lets the holder see information about other people.
    PRIVATE_DATA = "private_data"
    # Lets the holder delete something for everyone.
    DELETES = "deletes"


class RoleAssignmentSource(StrEnum):
    """How a user got a role.

    Attributes:
        ASSIGNED_BY_USER: Given to the user by another user.
        ASSIGNED_BY_SYSTEM: Given to the user by the system when their account was created.
        ASSIGNED_BY_GROUP: Given to a group the user belongs to.
    """

    ASSIGNED_BY_USER = "user"
    ASSIGNED_BY_SYSTEM = "system"
    ASSIGNED_BY_GROUP = "group"
