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

# Key in the session's `info` dictionary: the permission cache token read or stored by the last shared lookup. It is
# also the name of the token's key in Redis and of the token field of an entry.
PERMISSION_CACHE_TOKEN_KEY = "permission_cache_token"

# The first part of every Redis key of the permission cache.
PERMISSION_CACHE_OWNER = "permissions"

# The second part of the Redis key of an entry, followed by the user id.
USER_GRANTS_KEY = "user_grants"

# The field of an entry that holds the user's grants.
GRANTS_FIELD = "grants"
