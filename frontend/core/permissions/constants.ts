/** How many role assignments People & access shows before offering more. */
export const ASSIGNMENTS_PAGE_SIZE = 50;

/** How long a search box waits after the last keystroke before it searches, in milliseconds. */
export const ASSIGNMENT_SEARCH_DELAY_MS = 300;

/** The longest assignment search the API accepts. */
export const MAX_ASSIGNMENT_SEARCH_LENGTH = 50;

/** The scopes the interface has a name for. */
export const SCOPES = ["global", "plugin", "group", "user", "role", "whitelist"] as const;

/** The fewest letters to type before searching for users. */
export const MIN_USER_SEARCH_LENGTH = 2;

/** The most users a search for users returns. */
export const MAX_USER_SEARCH_RESULTS = 10;

/** The longest search for users the API accepts. */
export const MAX_USER_SEARCH_LENGTH = 50;

/** The most users or groups one assignment can give a role to, as the API allows. */
export const MAX_ASSIGNEES = 100;
