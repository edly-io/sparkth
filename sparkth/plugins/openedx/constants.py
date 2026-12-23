"""Constants for the Open edX plugin."""

# The plugin's registered name, and so the key a content contributor registers its Open edX
# builder under.
OPENEDX_PLUGIN_NAME = "openedx"

# Cache key prefix of a user's Open edX access token; the key is "<prefix>:<sparkth user id>".
OPENEDX_ACCESS_TOKEN_CACHE_PREFIX = "openedx:access-token"

# Seconds before Open edX's own expiry at which a cached access token expires.
OPENEDX_ACCESS_TOKEN_TTL_MARGIN_SECONDS = 60

# The only algorithm an author token from Studio may be signed with.
AUTHOR_TOKEN_ALGORITHM = "RS512"

# Cache key prefix of an author's Studio token; the key is "<prefix>:<sparkth user id>:<site id>".
STUDIO_AUTHOR_TOKEN_CACHE_PREFIX = "openedx:studio-token"

# Seconds before the author token's own expiry at which its cache entry and the session expire.
STUDIO_AUTHOR_TOKEN_TTL_MARGIN_SECONDS = 60

# Cache key prefix of a course access answer; the key is "<prefix>:<sparkth user id>:<site id>:<course key>".
STUDIO_COURSE_ACCESS_CACHE_PREFIX = "openedx:studio-access"

# Seconds a course access answer from Studio is reused.
STUDIO_COURSE_ACCESS_TTL_SECONDS = 300

# Seconds to wait for Studio to answer a course access check.
STUDIO_ACCESS_CHECK_TIMEOUT_SECONDS = 10

# The longest email a Sparkth account can hold.
EMAIL_MAX_LENGTH = 50
