import type { ASSIGNMENT_STEPS, ASSIGNEE_TYPES } from "@/core/permissions/constants";
import type { UserSummary } from "@/core/users/client";
import type { Schema } from "@/lib/api";
import type { ScopeName } from "@/lib/permissions/names";

export type RoleResponse = Schema<"RoleResponse">;
export type GroupResponse = Schema<"GroupResponse">;
export type RoleCreate = Schema<"RoleCreate">;
export type RoleUpdate = Schema<"RoleUpdate">;
export type PermissionResponse = Schema<"PermissionResponse">;
export type PermissionRisk = Schema<"PermissionRisk">;
export type UserRoleAssignmentResponse = Schema<"UserRoleAssignmentResponse">;
export type GroupRoleAssignmentResponse = Schema<"GroupRoleAssignmentResponse">;
export type RoleAssignmentListResponse = Schema<"RoleAssignmentListResponse">;
/** One role a user holds, given to them or held through a group; `source` tells which. */
export type RoleAssignmentResponse = RoleAssignmentListResponse["assignments"][number];

/** One object a scope can name, such as a group or a role. */
export interface ScopeObject {
  /** What the API knows the object by: a group's or role's id. */
  id: string;
  /** The object's name as the user reads it, such as "CS staff". */
  name: string;
}

/** The scope a role is assigned at, with its object if it names one. */
export interface Scope {
  /** Which scope it is, as the API names it: `global`, `group`, `role` and so on. */
  name: ScopeName;
  /** The object picked, or null for a scope that names none or before one is picked. */
  object: ScopeObject | null;
}

/** A user selected in a picker, by the id and name it needs. */
export type SelectedUser = Pick<UserSummary, "id" | "name">;

/** The type of assignee a role is given to: users or groups. */
export type AssigneeType = (typeof ASSIGNEE_TYPES)[number];

/** One step of giving a role. */
export type AssignmentStep = (typeof ASSIGNMENT_STEPS)[number];
