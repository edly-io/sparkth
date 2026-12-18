import type { PermissionCheckQuery } from "@/lib/permissions/client";

/**
 * What opening the Access & permissions section takes: every one of these checks must pass. An
 * object-bearing scope without an object id asks about any of its objects.
 */
export const PERMISSIONS_SECTION_CHECKS: PermissionCheckQuery[] = [
  { permission: "permission.read", scope: "global" },
  { permission: "role.read", scope: "role" },
  { permission: "group.read", scope: "group" },
];

/**
 * Reading the users and groups a role can be assigned to, which assigning one needs. Reading some
 * users is enough: the user search finds only those.
 */
export const ASSIGNEE_READ_CHECKS: PermissionCheckQuery[] = [
  { permission: "user.read", scope: "user" },
  { permission: "group.read", scope: "group" },
];

/** The permissions the Assign role page needs; it opens only when every one is allowed. */
export const ASSIGN_ROLE_CHECKS: PermissionCheckQuery[] = [
  { permission: "role.assign", scope: "role" },
  { permission: "role.read", scope: "role" },
  ...ASSIGNEE_READ_CHECKS,
  { permission: "permission.read", scope: "global" },
];
