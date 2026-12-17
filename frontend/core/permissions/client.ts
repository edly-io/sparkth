import { api, bearer, call, type paths } from "@/lib/api";
import type {
  GroupCreate,
  GroupMemberResponse,
  GroupResponse,
  GroupRoleAssignmentResponse,
  GroupUpdate,
  PermissionResponse,
  RoleAssignmentListResponse,
  RoleCreate,
  RoleResponse,
  RoleUpdate,
  Scope,
  UserRoleAssignmentResponse,
} from "@/core/permissions/types";

/** The roles the signed-in user may read, with each one's permissions. */
export async function listRoles(token: string): Promise<RoleResponse[]> {
  return call<RoleResponse[]>(() =>
    api.GET("/api/v1/permissions/roles", { headers: bearer(token) }),
  );
}

/** One role, with its permissions, how many hold it and its risks. */
export async function getRole(token: string, roleId: number): Promise<RoleResponse> {
  return call<RoleResponse>(() =>
    api.GET("/api/v1/permissions/roles/{role_id}", {
      params: { path: { role_id: roleId } },
      headers: bearer(token),
    }),
  );
}

/** The groups the signed-in user may read. */
export async function listGroups(token: string): Promise<GroupResponse[]> {
  return call<GroupResponse[]>(() =>
    api.GET("/api/v1/permissions/groups", { headers: bearer(token) }),
  );
}

/** Creates a group with no members or roles, and returns it. */
export async function createGroup(token: string, group: GroupCreate): Promise<GroupResponse> {
  return call<GroupResponse>(() =>
    api.POST("/api/v1/permissions/groups", { body: group, headers: bearer(token) }),
  );
}

/** One group, with how many members and roles it has. */
export async function getGroup(token: string, groupId: number): Promise<GroupResponse> {
  return call<GroupResponse>(() =>
    api.GET("/api/v1/permissions/groups/{group_id}", {
      params: { path: { group_id: groupId } },
      headers: bearer(token),
    }),
  );
}

/** The page of a group's members to load: how many, and how many to skip. */
export type GroupMemberPageQuery = NonNullable<
  paths["/api/v1/permissions/groups/{group_id}/members"]["get"]["parameters"]["query"]
>;

/** One page of a group's members, oldest first. */
export async function listGroupMembers(
  token: string,
  groupId: number,
  page: GroupMemberPageQuery,
): Promise<GroupMemberResponse[]> {
  return call<GroupMemberResponse[]>(() =>
    api.GET("/api/v1/permissions/groups/{group_id}/members", {
      params: { path: { group_id: groupId }, query: page },
      headers: bearer(token),
    }),
  );
}

/** The part of a group's roles one page asks for. */
export type GroupRolePageQuery = NonNullable<
  paths["/api/v1/permissions/groups/{group_id}/roles"]["get"]["parameters"]["query"]
>;

/** One page of the roles a group holds, oldest first. */
export async function listGroupRoles(
  token: string,
  groupId: number,
  page: GroupRolePageQuery,
): Promise<GroupRoleAssignmentResponse[]> {
  return call<GroupRoleAssignmentResponse[]>(() =>
    api.GET("/api/v1/permissions/groups/{group_id}/roles", {
      params: { path: { group_id: groupId }, query: page },
      headers: bearer(token),
    }),
  );
}

/** Adds users to a group and returns their memberships; someone already a member stays as they are. */
export async function addGroupMembers(
  token: string,
  groupId: number,
  userIds: number[],
): Promise<GroupMemberResponse[]> {
  return call<GroupMemberResponse[]>(() =>
    api.POST("/api/v1/permissions/groups/{group_id}/members", {
      params: { path: { group_id: groupId } },
      body: { user_ids: userIds },
      headers: bearer(token),
    }),
  );
}

/** Takes a user out of a group; someone who is not a member is left as they are. */
export async function removeGroupMember(
  token: string,
  groupId: number,
  userId: number,
): Promise<void> {
  await call(() =>
    api.DELETE("/api/v1/permissions/groups/{group_id}/members", {
      params: { path: { group_id: groupId } },
      body: { user_ids: [userId] },
      headers: bearer(token),
    }),
  );
}

/** Changes a group's name, its description or both; a field left out of `details` stays as it is. */
export async function updateGroup(
  token: string,
  groupId: number,
  details: GroupUpdate,
): Promise<GroupResponse> {
  return call<GroupResponse>(() =>
    api.PATCH("/api/v1/permissions/groups/{group_id}", {
      params: { path: { group_id: groupId } },
      body: details,
      headers: bearer(token),
    }),
  );
}

/** Deletes a group, taking its roles away from its members. */
export async function deleteGroup(token: string, groupId: number): Promise<void> {
  await call(() =>
    api.DELETE("/api/v1/permissions/groups/{group_id}", {
      params: { path: { group_id: groupId } },
      headers: bearer(token),
    }),
  );
}

/** Which role assignments to load; anything left out takes the backend's default. */
export type RoleAssignmentListQuery = NonNullable<
  paths["/api/v1/permissions/assignments"]["get"]["parameters"]["query"]
>;

/** One page of the role assignments the signed-in user may read, with the total across all pages. */
export async function listRoleAssignments(
  token: string,
  query: RoleAssignmentListQuery,
): Promise<RoleAssignmentListResponse> {
  return call<RoleAssignmentListResponse>(() =>
    api.GET("/api/v1/permissions/assignments", { params: { query }, headers: bearer(token) }),
  );
}

/** Creates a role with a name, an optional description and the permissions it starts with, if any. */
export async function createRole(token: string, role: RoleCreate): Promise<RoleResponse> {
  return call<RoleResponse>(() =>
    api.POST("/api/v1/permissions/roles", { body: role, headers: bearer(token) }),
  );
}

/** Every permission Sparkth and its plugins declare, with its label, description, category and risks. */
export async function listPermissions(token: string): Promise<PermissionResponse[]> {
  return call<PermissionResponse[]>(() =>
    api.GET("/api/v1/permissions", { headers: bearer(token) }),
  );
}

/** Makes the role grant exactly `permissions`, granting what it lacks and revoking the rest. */
export async function setRolePermissions(
  token: string,
  roleId: number,
  permissions: string[],
): Promise<RoleResponse> {
  return call<RoleResponse>(() =>
    api.PUT("/api/v1/permissions/roles/{role_id}/permissions", {
      params: { path: { role_id: roleId } },
      body: { permissions },
      headers: bearer(token),
    }),
  );
}

/** Changes a role's name, its description or both; a field left out of `details` stays as it is. */
export async function updateRoleDetails(
  token: string,
  roleId: number,
  details: RoleUpdate,
): Promise<RoleResponse> {
  return call<RoleResponse>(() =>
    api.PATCH("/api/v1/permissions/roles/{role_id}", {
      params: { path: { role_id: roleId } },
      body: details,
      headers: bearer(token),
    }),
  );
}

/** Deletes a role, taking it away from everyone who holds it. */
export async function deleteRole(token: string, roleId: number): Promise<void> {
  await call(() =>
    api.DELETE("/api/v1/permissions/roles/{role_id}", {
      params: { path: { role_id: roleId } },
      headers: bearer(token),
    }),
  );
}

/**
 * Which part of a role's assignments to load: at most `limit` of them, skipping the first `offset`.
 * Either left out takes the backend's default.
 */
export type RoleAssignmentPageQuery = NonNullable<
  paths["/api/v1/permissions/roles/{role_id}/assignments/users"]["get"]["parameters"]["query"]
>;

/** One page of the users given a role directly, each with the scope it is held at. */
export async function listRoleUserAssignments(
  token: string,
  roleId: number,
  page: RoleAssignmentPageQuery,
): Promise<UserRoleAssignmentResponse[]> {
  return call<UserRoleAssignmentResponse[]>(() =>
    api.GET("/api/v1/permissions/roles/{role_id}/assignments/users", {
      params: { path: { role_id: roleId }, query: page },
      headers: bearer(token),
    }),
  );
}

/** One page of the groups given a role, each with the scope it is held at. */
export async function listRoleGroupAssignments(
  token: string,
  roleId: number,
  page: RoleAssignmentPageQuery,
): Promise<GroupRoleAssignmentResponse[]> {
  return call<GroupRoleAssignmentResponse[]>(() =>
    api.GET("/api/v1/permissions/roles/{role_id}/assignments/groups", {
      params: { path: { role_id: roleId }, query: page },
      headers: bearer(token),
    }),
  );
}

/** Takes the role away from a user, by the id of the assignment that gave it. */
export async function revokeUserRoleAssignment(
  token: string,
  roleId: number,
  assignmentId: number,
): Promise<void> {
  await call(() =>
    api.DELETE("/api/v1/permissions/roles/{role_id}/assignments/users", {
      params: { path: { role_id: roleId } },
      body: { assignment_ids: [assignmentId] },
      headers: bearer(token),
    }),
  );
}

/** Takes the role away from a group, by the id of the assignment that gave it. */
export async function revokeGroupRoleAssignment(
  token: string,
  roleId: number,
  assignmentId: number,
): Promise<void> {
  await call(() =>
    api.DELETE("/api/v1/permissions/roles/{role_id}/assignments/groups", {
      params: { path: { role_id: roleId } },
      body: { assignment_ids: [assignmentId] },
      headers: bearer(token),
    }),
  );
}

/** Assigns the role to users, all at one scope. */
export async function assignRoleToUsers(
  token: string,
  roleId: number,
  userIds: number[],
  { name, object }: Scope,
): Promise<void> {
  await call(() =>
    api.POST("/api/v1/permissions/roles/{role_id}/assignments/users", {
      params: { path: { role_id: roleId } },
      body: { user_ids: userIds, scope: name, scope_object_id: object?.id ?? null },
      headers: bearer(token),
    }),
  );
}

/** Assigns the role to groups, all at one scope. */
export async function assignRoleToGroups(
  token: string,
  roleId: number,
  groupIds: number[],
  { name, object }: Scope,
): Promise<void> {
  await call(() =>
    api.POST("/api/v1/permissions/roles/{role_id}/assignments/groups", {
      params: { path: { role_id: roleId } },
      body: { group_ids: groupIds, scope: name, scope_object_id: object?.id ?? null },
      headers: bearer(token),
    }),
  );
}
