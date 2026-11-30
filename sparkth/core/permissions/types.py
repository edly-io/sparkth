"""Value objects of the permissions package."""

from dataclasses import dataclass
from typing import NamedTuple

from sparkth.core.models.user import User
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
