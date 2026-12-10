"""Constants of the permissions API."""

# The most checks one POST /permissions/can/batch request may ask.
MAX_PERMISSION_CHECKS = 50

# The most users one request may add to, or remove from, a group.
MAX_GROUP_MEMBER_CHANGES = 100

# The most users one request may give a role to, or the most assignments it may take away.
MAX_ROLE_ASSIGNMENT_CHANGES = 100

# How many users one page of GET /permissions/assignments holds by default, and at most.
DEFAULT_ASSIGNMENT_PAGE_SIZE = 50
MAX_ASSIGNMENT_PAGE_SIZE = 200

# The longest scope kind and the longest search text GET /permissions/assignments accepts as filters.
MAX_SCOPE_KIND_LENGTH = 50
MAX_ASSIGNMENT_SEARCH_LENGTH = 50

# The most roles, and the most scope kinds, one GET /permissions/assignments request may filter by.
MAX_ASSIGNMENT_FILTER_VALUES = 10
