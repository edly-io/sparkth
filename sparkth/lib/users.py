"""Public library for users.

It holds the user lookups and the exception for a user that does not exist.
"""

from sparkth.core.users.exceptions import UserNotFound
from sparkth.core.users.lookups import get_user, get_user_by_username, get_usernames, list_users

__all__ = ["UserNotFound", "get_user", "get_user_by_username", "get_usernames", "list_users"]
