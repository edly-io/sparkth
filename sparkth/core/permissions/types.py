"""Value objects of the permissions package."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

from sparkth.core.models.user import User
from sparkth.core.permissions.enums import RoleAssignmentSource
from sparkth.core.permissions.models import Group, GroupMembership, GroupRoleAssignment, RoleAssignment


@dataclass(frozen=True)
class RoleAssigneeCounts:
    """How many people hold a role directly, and how many groups hold it, through active assignments."""

    user_count: int
    group_count: int


class RoleAssignmentWithUser(NamedTuple):
    """A user's assignment of a role, with the user who holds it."""

    assignment: RoleAssignment
    user: User


class GroupMembershipWithUser(NamedTuple):
    """A membership in a group, with the user who is the member."""

    membership: GroupMembership
    user: User


class GroupRoleAssignmentWithGroup(NamedTuple):
    """A group's assignment of a role, with the group that holds it."""

    assignment: GroupRoleAssignment
    group: Group


@dataclass(frozen=True)
class RoleAssignmentSummary:
    """An active role a user holds at one scope."""

    id: int
    assignee_id: int
    assignee_name: str
    role_id: int
    role_name: str
    scope: str
    scope_object_id: str | None
    source: RoleAssignmentSource
    assigned_at: datetime


@dataclass(frozen=True)
class UserRoleAssignmentSummary(RoleAssignmentSummary):
    """An active role given to a user at one scope, by a user or by the system."""

    assignee_username: str


@dataclass(frozen=True)
class GroupRoleAssignmentSummary(RoleAssignmentSummary):
    """An active role a user holds at one scope through a group they belong to; ``id`` is the group's assignment."""

    assignee_username: str
    group_id: int
    group_name: str


@dataclass(frozen=True)
class RoleAssignmentsByUserPage:
    """The role assignment summaries of one page of users, with the total of users across all pages.

    Attributes:
        assignments: The role assignment summaries of the users on the page.
        total: The number of users across all pages.
    """

    assignments: list[UserRoleAssignmentSummary | GroupRoleAssignmentSummary]
    total: int


@dataclass(frozen=True)
class UserPermissionGrants:
    """Every permission a user holds, each with the scopes it is held at.

    The object id of a pair is None at a scope without objects.

    Attributes:
        scope_pairs_by_permission: The pairs of scope name and object id for each permission name.
    """

    scope_pairs_by_permission: Mapping[str, frozenset[tuple[str, str | None]]]

    def get_scope_pairs(self, permission_name: str) -> frozenset[tuple[str, str | None]]:
        """Get the pairs of scope name and object id at which a permission is held.

        Args:
            permission_name: The name of the permission.

        Returns:
            The pairs of scope name and object id, empty when the permission is held nowhere.
        """
        return self.scope_pairs_by_permission.get(permission_name, frozenset())
