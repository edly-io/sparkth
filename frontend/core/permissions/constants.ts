/** How many role assignments People & access shows before offering more. */
export const ASSIGNMENTS_PAGE_SIZE = 50;

/**
 * How long People & access waits after the last keystroke in its search box before it reloads, in
 * milliseconds.
 */
export const ASSIGNMENT_SEARCH_DELAY_MS = 300;

/** The longest assignment search the API accepts. */
export const MAX_ASSIGNMENT_SEARCH_LENGTH = 50;

/** The scopes the interface has a name for. */
export const SCOPES = ["global", "plugin", "group", "user", "role", "whitelist"] as const;
