import type { GroupTab } from "@/core/permissions/types";

/** Where the People & access tab lives. */
export const PEOPLE_AND_ACCESS_PATH = "/dashboard/permissions/people";

/** Where the Roles tab lives. */
export const ROLES_PATH = "/dashboard/permissions/roles";

/** Where the Roles tab's view comparing the roles' permissions lives. */
export const ROLES_COMPARE_PATH = `${ROLES_PATH}/compare`;

/** Where the Groups tab lives. */
export const GROUPS_PATH = "/dashboard/permissions/groups";

/** Where the page of the role with `roleId` lives. */
export function getRolePath(roleId: number): string {
  return `${ROLES_PATH}/role?id=${roleId}`;
}

/** Where the Assign role page lives. */
export const ASSIGN_ROLE_PATH = "/dashboard/permissions/assign";

/** Where the Assign role page lives, with the role with `roleId` already chosen. */
export function getAssignRolePath(roleId: number): string {
  return `${ASSIGN_ROLE_PATH}?role=${roleId}`;
}

/** The Assign role page's address, with a group already picked. */
export function getAssignRoleToGroupPath(groupId: number): string {
  return `${ASSIGN_ROLE_PATH}?group=${groupId}`;
}

/** Where the page of the group with `groupId` lives, opening on `tab` when given one. */
export function getGroupPath(groupId: number, tab?: GroupTab): string {
  const path = `${GROUPS_PATH}/group?id=${groupId}`;
  return tab ? `${path}&tab=${tab}` : path;
}
