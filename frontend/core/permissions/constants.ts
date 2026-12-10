/** How many role assignments People & access shows before offering more. */
export const ASSIGNMENTS_PAGE_SIZE = 50;

/** The longest search text the API accepts. */
export const MAX_SEARCH_QUERY_LENGTH = 50;

/** The scopes the interface has a name for. */
export const SCOPES = ["global", "plugin", "group", "user", "role", "whitelist"] as const;

/** The most users or groups one assignment can give a role to, as the API allows. */
export const MAX_ASSIGNEES = 100;

/** Who a role can be given to. */
export const ASSIGNMENT_CANDIDATES = ["users", "groups"] as const;

/** The steps of giving a role, in order. */
export const ASSIGNMENT_STEPS = ["who", "role", "where", "done"] as const;
