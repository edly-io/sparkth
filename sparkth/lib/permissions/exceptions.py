from sparkth.core.permissions.exceptions import (
    GroupAlreadyExists,
    GroupNotFound,
    InvalidScopeObjectId,
    PermissionNotFound,
    PermissionNotGrantableAtScope,
    PermissionScopeNotFound,
    RoleAlreadyAssigned,
    RoleAlreadyExists,
    RoleAssignmentNotFound,
    RoleIsBuiltin,
    RoleNotFound,
)

__all__ = [
    "GroupNotFound",
    "GroupAlreadyExists",
    "RoleNotFound",
    "RoleAlreadyExists",
    "RoleAlreadyAssigned",
    "RoleAssignmentNotFound",
    "RoleIsBuiltin",
    "PermissionNotFound",
    "PermissionNotGrantableAtScope",
    "PermissionScopeNotFound",
    "InvalidScopeObjectId",
]
