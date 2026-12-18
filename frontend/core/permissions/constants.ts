/** How many role assignments People & access shows before offering more. */
export const ASSIGNMENTS_PAGE_SIZE = 50;

/** The focus key for a list's no-entries message. */
export const EMPTY_LIST_FOCUS_KEY = "empty";

/** The focus key for a list's Show more button. */
export const SHOW_MORE_FOCUS_KEY = "more";

/** The longest search text the API accepts. */
export const MAX_SEARCH_QUERY_LENGTH = 50;

/** The most users or groups one assignment can give a role to, as the API allows. */
export const MAX_ASSIGNEES = 100;

/** The most users one Add members can add to a group, as the API allows. */
export const MAX_MEMBERS_ADDED = 100;

/** The types of assignee a role can be given to. */
export const ASSIGNEE_TYPES = ["users", "groups"] as const;

/** The group page's tabs, in the order shown. */
export const GROUP_TABS = ["members", "roles", "history"] as const;

/** The steps of giving a role, in order. */
export const ASSIGNMENT_STEPS = ["who", "role", "where", "done"] as const;

/** The catalog key of each message a history can show for a change to a name or description. */
export const HISTORY_UPDATE_MESSAGES = [
  "updated",
  "renamed",
  "described",
  "renamedAndDescribed",
] as const;

/** The catalog key of each message a role's history can show. */
export const ROLE_HISTORY_MESSAGES = [
  "created",
  ...HISTORY_UPDATE_MESSAGES,
  "permissionGranted",
  "permissionRevoked",
  "assigned",
  "revoked",
  "other",
] as const;

/** The message a role's history shows for each event, by the event's category and action. */
export const ROLE_HISTORY_EVENTS = {
  "role.created": "created",
  "role.updated": "updated",
  "role.permission_granted": "permissionGranted",
  "role.permission_revoked": "permissionRevoked",
  "role.assigned": "assigned",
  "role.unassigned": "revoked",
  "group.role_assigned": "assigned",
  "group.role_revoked": "revoked",
} as const satisfies Record<string, (typeof ROLE_HISTORY_MESSAGES)[number]>;

/** The catalog key of each message a group's history can show. */
export const GROUP_HISTORY_MESSAGES = [
  "created",
  ...HISTORY_UPDATE_MESSAGES,
  "memberAdded",
  "memberRemoved",
  "roleAssigned",
  "roleRevoked",
  "other",
] as const;

/** The message a group's history shows for each event, by the event's category and action. */
export const GROUP_HISTORY_EVENTS = {
  "group.created": "created",
  "group.updated": "updated",
  "group.member_added": "memberAdded",
  "group.member_removed": "memberRemoved",
  "group.role_assigned": "roleAssigned",
  "group.role_revoked": "roleRevoked",
} as const satisfies Record<string, (typeof GROUP_HISTORY_MESSAGES)[number]>;
