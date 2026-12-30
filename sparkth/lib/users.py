"""Public library for users.

It holds the user lookups, the record of which LMS user a Sparkth user is, and the exceptions of both.
"""

from sparkth.core.models.user_mapping import LmsUserMapping
from sparkth.core.users.enums import LmsIdentityKind
from sparkth.core.users.exceptions import LmsUserAlreadyMapped, UserAlreadyMappedToLms, UserNotFound
from sparkth.core.users.lookups import get_user, get_user_by_username, get_usernames, list_users
from sparkth.core.users.mappings import (
    create_lms_user_mapping,
    get_lms_user_mapping_by_lms_user_id_or_none,
    get_lms_user_mapping_by_user_id_or_none,
    soft_delete_lms_user_mapping,
)

__all__ = [
    "LmsIdentityKind",
    "LmsUserAlreadyMapped",
    "LmsUserMapping",
    "UserAlreadyMappedToLms",
    "UserNotFound",
    "create_lms_user_mapping",
    "get_lms_user_mapping_by_lms_user_id_or_none",
    "get_lms_user_mapping_by_user_id_or_none",
    "get_user",
    "get_user_by_username",
    "get_usernames",
    "list_users",
    "soft_delete_lms_user_mapping",
]
