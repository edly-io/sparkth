"""Public API for the permissions framework.

Application code and plugins import the permissions surface from here, never from
``sparkth.core.permissions`` or the hook modules directly. A plugin declares its
permissions and scope kinds at module level in its ``plugin.py``, or in a module of the plugin
that its routes import when they need the constant, with ``Permission.create()``
and ``PermissionScope.create()`` (or ``ObjectlessPermissionScope.create()`` for a singleton
scope), never in the plugin class's ``__init__``, which runs more than once. Each permission
says what it is for and declares the scopes it can be granted at::

    from sparkth.lib.i18n import gettext_noop
    from sparkth.lib.permissions import Permission
    from sparkth.lib.permissions.scopes import GLOBAL, PermissionScope

    COURSE = PermissionScope.create("course", parent=GLOBAL)
    COURSE_GRADE = Permission.create(
        "course.grade",
        gettext_noop("Grade courses"),
        gettext_noop("Mark submissions in a course."),
        gettext_noop("Courses"),
        (COURSE,),
    )
"""

from sparkth.core.permissions import (
    ANALYTICS_READ,
    AUDIT_READ,
    EMAIL_WHITELIST_CREATE,
    EMAIL_WHITELIST_DELETE,
    EMAIL_WHITELIST_READ,
    FILE_UPLOAD,
    GROUP_CREATE,
    GROUP_DELETE,
    GROUP_MEMBER_ADD,
    GROUP_MEMBER_REMOVE,
    GROUP_READ,
    GROUP_UPDATE,
    LLM_CONFIG_CREATE,
    LLM_CONFIG_DELETE,
    LLM_CONFIG_READ,
    LLM_CONFIG_UPDATE,
    PERMISSION_READ,
    PLUGIN_MANAGE,
    PLUGIN_USE,
    ROLE_ASSIGN,
    ROLE_CREATE,
    ROLE_DELETE,
    ROLE_READ,
    ROLE_REVOKE,
    ROLE_UPDATE,
    USER_READ,
    Permission,
    get_permission,
)
from sparkth.core.permissions.cache import replace_permission_cache_token
from sparkth.core.permissions.constants import PLUGIN_USER_ROLE, SPARKTH_USER_ROLE
from sparkth.core.permissions.dependencies import get_listed_owner_id, object_id_str_to_int
from sparkth.core.permissions.engine import (
    PermissionCheckQuery,
    batched_can,
    can,
    get_accessible_scope_role_assignments,
)
from sparkth.core.permissions.enums import PermissionRisk, RoleAssignmentSource
from sparkth.core.permissions.groups import (
    add_group_member,
    assign_role_to_group,
    get_group_by_name,
    remove_group_member,
    revoke_role_from_group,
)
from sparkth.core.permissions.role_assignments import assign_default_roles, assign_role_to_user, revoke_role
from sparkth.core.permissions.scopes import get_permission_scope
from sparkth.core.permissions.scopes.objects import (
    get_accessible_scope_object_filter,
    get_permission_scope_objects,
    get_scope_object_ids,
)

__all__ = [
    "SPARKTH_USER_ROLE",
    "PLUGIN_USER_ROLE",
    "PermissionCheckQuery",
    "assign_default_roles",
    "add_group_member",
    "assign_role_to_user",
    "assign_role_to_group",
    "batched_can",
    "can",
    "get_accessible_scope_object_filter",
    "get_accessible_scope_role_assignments",
    "get_listed_owner_id",
    "object_id_str_to_int",
    "get_group_by_name",
    "get_permission",
    "get_permission_scope",
    "get_permission_scope_objects",
    "get_scope_object_ids",
    "remove_group_member",
    "replace_permission_cache_token",
    "revoke_role",
    "revoke_role_from_group",
    "Permission",
    "PermissionRisk",
    "RoleAssignmentSource",
    "EMAIL_WHITELIST_READ",
    "EMAIL_WHITELIST_CREATE",
    "EMAIL_WHITELIST_DELETE",
    "ROLE_CREATE",
    "ROLE_READ",
    "ROLE_UPDATE",
    "ROLE_DELETE",
    "ROLE_ASSIGN",
    "ROLE_REVOKE",
    "GROUP_CREATE",
    "GROUP_READ",
    "GROUP_UPDATE",
    "GROUP_DELETE",
    "GROUP_MEMBER_ADD",
    "GROUP_MEMBER_REMOVE",
    "PERMISSION_READ",
    "ANALYTICS_READ",
    "AUDIT_READ",
    "USER_READ",
    "LLM_CONFIG_CREATE",
    "LLM_CONFIG_READ",
    "LLM_CONFIG_UPDATE",
    "LLM_CONFIG_DELETE",
    "PLUGIN_USE",
    "PLUGIN_MANAGE",
    "FILE_UPLOAD",
]
