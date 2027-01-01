"""Pydantic models for the permissions API.

Covers permission checks, role management, group management and role assignments.
"""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

from sparkth.api.v1.permissions.constants import (
    DEFAULT_ASSIGNMENT_PAGE_SIZE,
    MAX_ASSIGNMENT_FILTER_VALUES,
    MAX_ASSIGNMENT_PAGE_SIZE,
    MAX_ASSIGNMENT_SEARCH_LENGTH,
    MAX_GROUP_MEMBER_CHANGES,
    MAX_ROLE_ASSIGNMENT_CHANGES,
    MAX_SCOPE_KIND_LENGTH,
)
from sparkth.core.models.user import User
from sparkth.core.permissions.enums import PermissionRisk, RoleAssignmentSource
from sparkth.core.permissions.models import Group, GroupMembership, GroupRoleAssignment, RoleAssignment


class PermissionCheck(BaseModel):
    """One check: does the current user hold a permission at a scope?"""

    permission: str = Field(description="Permission name to check, e.g. 'analytics.read'.")
    scope: str = Field(description="Scope kind to check at, e.g. 'global'.")
    scope_object_id: str | None = Field(
        None, description="Object id for an object-bearing scope. Omit it to ask about any object of the scope."
    )


class PermissionCheckResult(PermissionCheck):
    """A check and its answer."""

    allowed: bool


class PermissionResponse(BaseModel):
    """A permission a role can hold, with what it is for, in the request's language."""

    name: str
    label: str = Field(description="What the permission lets its holder do, e.g. 'Edit roles'.")
    description: str = Field(description="One sentence on what the permission allows.")
    category: str = Field(description="The category the permission is listed under, e.g. 'Users & access'.")
    risks: list[PermissionRisk] = Field(description="The reasons to think twice before granting the permission.")
    requires: list[str] = Field(description="The permissions a holder also needs for this one to be of use.")
    scopes: list[str] = Field(description="Every scope the permission can be granted at, in alphabetical order.")


class RoleCreate(BaseModel):
    """A new role: its name, description and the permissions it starts with (none by default).

    The permissions are either listed or taken from the role to duplicate, never both.
    """

    name: str = Field(min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=255)
    permissions: list[str] = Field(default_factory=list)
    duplicate_of: int | None = Field(
        default=None, description="The id of a role whose permissions the new role starts with."
    )

    @model_validator(mode="after")
    def _require_one_source_of_permissions(self) -> Self:
        if self.permissions and self.duplicate_of is not None:
            raise ValueError("permissions and duplicate_of cannot both be provided")
        return self


class RoleUpdate(BaseModel):
    # Both optional: a field left unset is unchanged (PATCH semantics). A fully-empty update
    # (neither field provided) is rejected by the validator below so it can't silently no-op.
    name: str | None = Field(default=None, min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def _require_name_or_description(self) -> Self:
        if self.name is None and self.description is None:
            raise ValueError("at least one of name or description must be provided")
        return self


class RoleResponse(BaseModel):
    id: int
    name: str
    description: str | None
    permissions: list[str]
    is_builtin: bool
    is_default: bool = Field(description="Whether every account is given this role when it is created.")
    user_count: int = Field(description="How many people hold this role directly, at any scope.")
    group_count: int = Field(description="How many groups hold this role, at any scope.")
    risks: list[PermissionRisk] = Field(description="The reasons to think twice before giving someone this role.")


class RolePermissionsSet(BaseModel):
    """Every permission the role should grant once saved; anything else it grants is revoked."""

    permissions: list[str]


class GroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=255)


class GroupUpdate(BaseModel):
    # Both optional: a field left unset is unchanged (PATCH semantics). A fully-empty update
    # (neither field provided) is rejected by the validator below so it can't silently no-op.
    # Known limitation (shared with RoleUpdate): because None means "unchanged", a description
    # can never be cleared back to null through this schema — that needs an explicit sentinel.
    name: str | None = Field(default=None, min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def _require_name_or_description(self) -> Self:
        if self.name is None and self.description is None:
            raise ValueError("at least one of name or description must be provided")
        return self


class GroupResponse(BaseModel):
    id: int
    name: str
    description: str | None
    member_count: int = Field(description="How many members the group has. Deleted accounts are left out.")
    role_count: int = Field(description="How many roles the group holds. A role held at several scopes counts once.")


class GroupMembersChange(BaseModel):
    """The users an add or remove request names."""

    user_ids: list[int] = Field(min_length=1, max_length=MAX_GROUP_MEMBER_CHANGES)


class GroupMemberResponse(BaseModel):
    """A member of a group: who they are and when they were added, without their email address."""

    user_id: int
    name: str
    username: str
    added_at: datetime

    @classmethod
    def from_membership(cls, membership: GroupMembership, user: User) -> Self:
        """Build the response for a member from their membership and user rows."""
        return cls(user_id=membership.user_id, name=user.name, username=user.username, added_at=membership.created_at)


class GroupRoleAssignmentResponse(BaseModel):
    """A role a group holds: the group, the role, the scope it is held at and when it was given."""

    id: int
    group_id: int
    group_name: str
    role_id: int
    role_name: str
    scope: str
    scope_object_id: str | None
    assigned_at: datetime

    @classmethod
    def from_assignment(cls, assignment: GroupRoleAssignment, group: Group, role_name: str) -> Self:
        """Build the response for a group's role assignment. Raises when the assignment has no id."""
        if assignment.id is None:
            raise RuntimeError(f"Group role assignment has no id: {assignment!r}")
        return cls(
            id=assignment.id,
            group_id=assignment.group_id,
            group_name=group.name,
            role_id=assignment.role_id,
            role_name=role_name,
            scope=assignment.scope,
            scope_object_id=assignment.scope_object_id,
            assigned_at=assignment.created_at,
        )


class RoleAssignmentCreate(BaseModel):
    """The scope a role is given at, with the input limits shared by every assignment request."""

    scope: str = Field(min_length=1, max_length=50, description="Scope kind to give the role at, e.g. 'global'.")
    scope_object_id: str | None = Field(
        default=None,
        max_length=100,
        description="The object the scope names. Leave it out for a scope without objects.",
    )


class UserRoleAssignmentsCreate(RoleAssignmentCreate):
    """The users to give a role to, all at one scope, in one request."""

    user_ids: list[int] = Field(min_length=1, max_length=MAX_ROLE_ASSIGNMENT_CHANGES)


class GroupRoleAssignmentsCreate(RoleAssignmentCreate):
    """The groups to give a role to, all at one scope, in one request."""

    group_ids: list[int] = Field(min_length=1, max_length=MAX_ROLE_ASSIGNMENT_CHANGES)


class RoleAssignmentsRevoke(BaseModel):
    """The ids of the role assignments to take away in one request."""

    assignment_ids: list[int] = Field(min_length=1, max_length=MAX_ROLE_ASSIGNMENT_CHANGES)


class UserRoleAssignmentResponse(BaseModel):
    """A role a user holds: the user, the role, the scope it is held at and when it was given.

    The user's email address is left out.
    """

    id: int
    user_id: int
    name: str
    username: str
    role_id: int
    role_name: str
    scope: str
    scope_object_id: str | None
    assigned_at: datetime

    @classmethod
    def from_assignment(cls, assignment: RoleAssignment, user: User, role_name: str) -> Self:
        """Build the response for a user's role assignment. Raises when the assignment has no id."""
        if assignment.id is None:
            raise RuntimeError(f"Role assignment has no id: {assignment!r}")
        return cls(
            id=assignment.id,
            user_id=assignment.user_id,
            name=user.name,
            username=user.username,
            role_id=assignment.role_id,
            role_name=role_name,
            scope=assignment.scope,
            scope_object_id=assignment.scope_object_id,
            assigned_at=assignment.created_at,
        )


class RoleAssignmentSummaryResponse(BaseModel):
    """One role a user holds, at one scope."""

    id: int
    assignee_id: int
    assignee_name: str
    assignee_username: str
    role_id: int
    role_name: str
    scope: str
    scope_object_id: str | None
    assigned_at: datetime


class UserRoleAssignmentSummaryResponse(RoleAssignmentSummaryResponse):
    """A role given to the user themselves, by a user or by the system."""

    source: Literal[RoleAssignmentSource.ASSIGNED_BY_USER, RoleAssignmentSource.ASSIGNED_BY_SYSTEM] = Field(
        description="Who gave the role: a user, or the system when the account was created."
    )


class GroupRoleAssignmentSummaryResponse(RoleAssignmentSummaryResponse):
    """A role the user holds through a group they belong to; its id is the group's assignment."""

    source: Literal[RoleAssignmentSource.ASSIGNED_BY_GROUP]
    group_id: int = Field(description="The group the role is held through.")
    group_name: str = Field(description="That group's name.")


class RoleAssignmentListQuery(BaseModel):
    """Which role assignments to list: optional filters, and which page of users."""

    role_id: list[Annotated[int, Field(ge=1)]] | None = Field(
        default=None,
        max_length=MAX_ASSIGNMENT_FILTER_VALUES,
        description="Filter the assignments by any of these roles.",
    )
    scope: list[Annotated[str, Field(max_length=MAX_SCOPE_KIND_LENGTH)]] | None = Field(
        default=None,
        max_length=MAX_ASSIGNMENT_FILTER_VALUES,
        description="Filter the assignments by any of these scope kinds.",
    )
    search: str | None = Field(
        default=None,
        max_length=MAX_ASSIGNMENT_SEARCH_LENGTH,
        pattern=r"\S",
        description="Filter the users by name, matching every word of this text. A search of only spaces is refused.",
    )
    limit: int = Field(
        default=DEFAULT_ASSIGNMENT_PAGE_SIZE, ge=1, le=MAX_ASSIGNMENT_PAGE_SIZE, description="The most users to list."
    )
    offset: int = Field(default=0, ge=0, description="How many users to skip.")


class RoleAssignmentListResponse(BaseModel):
    """The role assignments of one page of users, with how many users there are across all pages."""

    assignments: list[
        Annotated[UserRoleAssignmentSummaryResponse | GroupRoleAssignmentSummaryResponse, Field(discriminator="source")]
    ]
    total: int
