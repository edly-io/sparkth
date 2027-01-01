"""Public library for users.

It holds the user lookups, the exception for a user that does not exist, and the kinds of id an LMS has for a person.
"""

from sparkth.core.users.enums import LmsIdentityKind
from sparkth.core.users.exceptions import UserNotFound
from sparkth.core.users.lookups import get_user, get_user_by_username, get_usernames, list_users

__all__ = [
    "LmsIdentityKind",
    "UserNotFound",
    "get_user",
    "get_user_by_username",
    "get_usernames",
    "list_users",
]
