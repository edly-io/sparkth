import type {
  ASSIGNMENT_STEPS,
  ASSIGNEE_TYPES,
  ROLE_HISTORY_EVENTS,
} from "@/core/permissions/constants";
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

/** The type of assignee a role is given to: users or groups. */
export type AssigneeType = (typeof ASSIGNEE_TYPES)[number];

/** One step of giving a role. */
export type AssignmentStep = (typeof ASSIGNMENT_STEPS)[number];

/** The catalog key of an event in a role's history, or "other" for an event without one. */
export type RoleHistoryEvent =
  | (typeof ROLE_HISTORY_EVENTS)[keyof typeof ROLE_HISTORY_EVENTS]
  | "other";

/** The catalog key of an entry's message: an update reads as a rename or a description change. */
export type RoleHistoryMessage = Exclude<RoleHistoryEvent, "updated"> | "renamed" | "described";
