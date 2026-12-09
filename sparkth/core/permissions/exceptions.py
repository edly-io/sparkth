from sparkth.lib.i18n import _


class RoleNotFound(Exception):
    """Raised when a role referenced by name does not exist."""

    def __init__(self, role_name: str) -> None:
        super().__init__(_("Role not found: {role_name}").format(role_name=role_name))
        self.role_name = role_name


class PermissionNotFound(Exception):
    """Raised when a permission referenced by name is not registered."""

    def __init__(self, permission: str) -> None:
        super().__init__(_("Permission not found: {permission}").format(permission=permission))
        self.permission = permission


class PermissionNotGrantableAtScope(Exception):
    """Raised when a role is assigned at a scope where one of its permissions cannot be granted."""

    def __init__(self, permission: str, scope: str) -> None:
        super().__init__(
            _("The {permission} permission can't be granted at the {scope} scope.").format(
                permission=permission, scope=scope
            )
        )
        self.permission = permission
        self.scope = scope


class PermissionScopeNotFound(Exception):
    """Raised when a permission scope referenced by name is not registered."""

    def __init__(self, name: str) -> None:
        super().__init__(_("Permission scope not found: {name}").format(name=name))
        self.name = name


class RoleAlreadyExists(Exception):
    """Raised when creating or renaming a role to a name that is already taken."""

    def __init__(self, name: str) -> None:
        super().__init__(_("Role already exists: {name}").format(name=name))
        self.name = name


class RoleAlreadyAssigned(Exception):
    """Raised when a user or a group is given a role it already holds at that scope."""

    def __init__(self, role_name: str, scope: str) -> None:
        super().__init__(
            _("The {role_name} role is already assigned at the {scope} scope.").format(role_name=role_name, scope=scope)
        )
        self.role_name = role_name
        self.scope = scope


class RoleIsBuiltin(Exception):
    """Raised when changing or deleting a role shipped with Sparkth."""

    def __init__(self, role_name: str) -> None:
        super().__init__(
            _("The {name} role comes with Sparkth and can't be changed or deleted.").format(name=role_name)
        )
        self.role_name = role_name


class GroupNotFound(Exception):
    """Raised when a group referenced by id or name does not exist."""

    def __init__(self, name: str) -> None:
        super().__init__(_("Group not found: {name}").format(name=name))
        self.name = name


class GroupAlreadyExists(Exception):
    """Raised when creating or renaming a group to a name that is already taken."""

    def __init__(self, name: str) -> None:
        super().__init__(_("Group already exists: {name}").format(name=name))
        self.name = name


class RoleAssignmentNotFound(Exception):
    """Raised when a role assignment referenced by id does not exist, is revoked, or belongs to another role."""

    def __init__(self, assignment_id: int) -> None:
        super().__init__(_("Role assignment not found: {assignment_id}").format(assignment_id=assignment_id))
        self.assignment_id = assignment_id


class InvalidScopeObjectId(Exception):
    """Raised when a scope cannot name the object id it is given.

    An objectless scope must name no object and an object-bearing scope must name one. An object id
    containing the path separator is rejected. The database stays ignorant of the scope vocabulary,
    so these are checked in code.
    """

    def __init__(self, scope: str, scope_object_id: str | None) -> None:
        super().__init__(
            _("Invalid scope/object-id pairing for scope {scope!r}: {scope_object_id!r}").format(
                scope=scope, scope_object_id=scope_object_id
            )
        )
        self.scope = scope
        self.scope_object_id = scope_object_id
