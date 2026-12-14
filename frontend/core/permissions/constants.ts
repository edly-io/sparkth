/** How many role assignments People & access shows before offering more. */
export const ASSIGNMENTS_PAGE_SIZE = 50;

/** The longest search text the API accepts. */
export const MAX_SEARCH_QUERY_LENGTH = 50;

/** The scopes the interface has a name for. */
export const SCOPES = ["global", "plugin", "group", "user", "role", "whitelist"] as const;

/** The most users or groups one assignment can give a role to, as the API allows. */
export const MAX_ASSIGNEES = 100;

/** The types of assignee a role can be given to. */
export const ASSIGNEE_TYPES = ["users", "groups"] as const;

/** The steps of giving a role, in order. */
export const ASSIGNMENT_STEPS = ["who", "role", "where", "done"] as const;

/** The catalog key of each message a role's history can show. */
export const ROLE_HISTORY_MESSAGES = [
  "created",
  "renamed",
  "described",
  "deleted",
  "permissionGranted",
  "permissionRevoked",
  "personAssigned",
  "personRevoked",
  "groupAssigned",
  "groupRevoked",
  "other",
] as const;

/** The message a role's history shows for each event, by the event's category and action. */
export const ROLE_HISTORY_EVENTS = {
  "role.created": "created",
  // Reads as "described" when the update did not change the name.
  "role.updated": "renamed",
  "role.deleted": "deleted",
  "role.permission_granted": "permissionGranted",
  "role.permission_revoked": "permissionRevoked",
  "role.assigned": "personAssigned",
  "role.unassigned": "personRevoked",
  "group.role_assigned": "groupAssigned",
  "group.role_revoked": "groupRevoked",
} as const satisfies Record<string, (typeof ROLE_HISTORY_MESSAGES)[number]>;

/** The states loading the next page of a list can be in. */
export const MORE_STATES = ["idle", "loading", "failed"] as const;
