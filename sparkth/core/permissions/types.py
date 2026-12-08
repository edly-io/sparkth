"""Value objects of the permissions package."""

from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

from sparkth.core.models.user import User
from sparkth.core.permissions.enums import GrantSource
from sparkth.core.permissions.models import Group, GroupMembership, GroupRoleAssignment, RoleAssignment


@dataclass(frozen=True)
class RoleAssigneeCounts:
    """How many people hold a role directly, and how many groups hold it, through active assignments."""

    user_count: int
    group_count: int


@dataclass(frozen=True)
class GroupMemberAndRoleCounts:
    """How many members a group has and how many roles it holds.

    Attributes:
        member_count: The active members whose account is not deleted.
        role_count: The roles the group holds, each counted once however many scopes it holds it at.
    """

    member_count: int
    role_count: int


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
    """An active role a user holds at one scope."""

    id: int
    assignee_id: int
    assignee_name: str
    role_id: int
    role_name: str
    scope: str
    scope_object_id: str | None
    source: GrantSource
    assigned_at: datetime


@dataclass(frozen=True)
class UserRoleGrant(RoleGrant):
    """An active role given to a user at one scope, by a user or by the system."""

    assignee_username: str


@dataclass(frozen=True)
class GroupRoleGrant(RoleGrant):
    """An active role a user holds at one scope through a group they belong to; ``id`` is the group's assignment."""

    assignee_username: str
    group_id: int
    group_name: str


@dataclass(frozen=True)
class RoleGrantsByUserPage:
    """The role grants of one page of users, with the total of users across all pages."""

    grants: list[UserRoleGrant | GroupRoleGrant]
    total: int
