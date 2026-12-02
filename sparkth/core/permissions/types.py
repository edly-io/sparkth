"""Value objects of the permissions package."""

from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

from sparkth.core.models.user import User
from sparkth.core.permissions.enums import AssigneeType, GrantSource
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
class RoleGrant:
    """An active assignment of a role to a user or a group, at one scope.

    A role a person holds through a group names that group; ``id`` is then the group's assignment.
    """

    id: int
    assignee_type: AssigneeType
    assignee_id: int
    assignee_name: str
    role_id: int
    role_name: str
    scope: str
    scope_object_id: str | None
    source: GrantSource
    assigned_at: datetime
    assignee_username: str | None = None
    group_id: int | None = None
    group_name: str | None = None


@dataclass(frozen=True)
class RoleGrantPage:
    """One page of role grants, with the total across all pages of what the page counts."""

    grants: list[RoleGrant]
    total: int
