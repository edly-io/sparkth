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


class AssigneeType(StrEnum):
    """What a role is assigned to."""

    USER = "user"
    GROUP = "group"


class GrantSource(StrEnum):
    """Who gave an assignee a role."""

    # Given to that person or group by a user.
    GRANTED_BY_USER = "user"
    # Given to the account by the system when it was created.
    GRANTED_BY_SYSTEM = "system"
    # Given to a group the person belongs to.
    GRANTED_THROUGH_GROUP = "group"
