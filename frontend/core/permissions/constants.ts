/** How many role assignments People & access shows before offering more. */
export const ASSIGNMENTS_PAGE_SIZE = 50;

/** How long a search box waits after the last keystroke before it searches, in milliseconds. */
export const SEARCH_DELAY_MS = 300;

/** The fewest letters to type before a search runs. */
export const MIN_SEARCH_QUERY_LENGTH = 2;

/** The longest search text the API accepts. */
export const MAX_SEARCH_QUERY_LENGTH = 50;

/** The scopes the interface has a name for. */
export const SCOPES = ["global", "plugin", "group", "user", "role", "whitelist"] as const;

/** The most users a search for users returns. */
export const MAX_USER_SEARCH_RESULTS = 10;

/** The most users or groups one assignment can give a role to, as the API allows. */
export const MAX_ASSIGNEES = 100;
