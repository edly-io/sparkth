"""Constants of the permissions package."""

# Joins the segments of a scope path, root first (org:5/course:123).
SCOPE_PATH_SEPARATOR = "/"

# Joins a scope name and an object id inside one scope path segment (course:123).
SCOPE_SEGMENT_SEPARATOR = ":"

# The role every account holds at its own user scope.
SPARKTH_USER_ROLE = "sparkth_user"

# The role every account holds at global, letting it use every plugin.
PLUGIN_USER_ROLE = "plugin_user"

# The roles every account is given when it is created.
DEFAULT_ROLES = frozenset({SPARKTH_USER_ROLE, PLUGIN_USER_ROLE})

# Key in the session's `info` dictionary: the grants of each user the session has read, by user id.
SESSION_PERMISSION_CACHE_KEY = "session_permission_cache"

# Key in the session's `info` dictionary: True once the session has written grants (the mark).
GRANTS_WRITTEN_MARK_KEY = "permission_grants_written"

PERMISSION_CACHE_TOKEN_KEY = "permission_cache_token"
"""The key in a session's info dictionary of the permission cache token its last shared lookup read or created."""

PERMISSION_CACHE_TOKEN_CACHE_KEY = "permissions:permission_cache_token"
"""The Redis key the permission cache token is stored under."""

USER_GRANTS_CACHE_PREFIX = "permissions:user_grants"
"""The start of the Redis key of a user's entry: this prefix, a colon and the user id."""
