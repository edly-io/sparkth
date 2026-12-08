import type { ASSIGN_STEPS, ASSIGN_TO } from "@/core/permissions/constants";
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

/** A user selected in a picker, by the id and name it needs. */
export type SelectedUser = Pick<UserSummary, "id" | "name">;

/** Who a role is given to: several users or several groups. */
export type AssignTo = (typeof ASSIGN_TO)[number];

/** One step of giving a role. */
export type AssignStep = (typeof ASSIGN_STEPS)[number];
