import type { ASSIGN_STEPS, ASSIGN_TO, SCOPES } from "@/core/permissions/constants";
import type { UserSummary } from "@/core/users/client";
import type { Schema } from "@/lib/api";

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

/** A scope a role can be given at. */
export type Scope = (typeof SCOPES)[number];

/** One object a scope can name, such as a group or a role, by its id and the name shown for it. */
export interface ScopeObject {
  id: string;
  name: string;
}

/** Where a role is given: a scope and, for a scope that names one, which of its objects. */
export interface ScopeChoice {
  scope: Scope;
  object: ScopeObject | null;
}

/** A user selected in a picker, by the id and name it needs. */
export type SelectedUser = Pick<UserSummary, "id" | "name">;

/** Who a role is given to: several users or several groups. */
export type AssignTo = (typeof ASSIGN_TO)[number];

/** One step of giving a role. */
export type AssignStep = (typeof ASSIGN_STEPS)[number];

/** What was assigned, as the Done step says it; `scopeObject` is empty for a scope that names none. */
export interface AssignedSummary {
  role: string;
  assignees: string;
  scope: Scope;
  scopeObject: string;
}
