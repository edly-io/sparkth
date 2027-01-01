import type {
  ASSIGNMENT_STEPS,
  ASSIGNEE_TYPES,
  GROUP_HISTORY_MESSAGES,
  GROUP_TABS,
  HISTORY_UPDATE_MESSAGES,
  ROLE_HISTORY_MESSAGES,
} from "@/core/permissions/constants";
import type { UserSummary } from "@/core/users/client";
import type { Schema } from "@/lib/api";
import type { ScopeName } from "@/lib/permissions/names";

export type RoleResponse = Schema<"RoleResponse">;
export type GroupResponse = Schema<"GroupResponse">;
export type GroupCreate = Schema<"GroupCreate">;
export type GroupUpdate = Schema<"GroupUpdate">;
export type GroupMemberResponse = Schema<"GroupMemberResponse">;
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
  id: string;
  /** The name people read, such as "CS staff". */
  name: string;
}

/** The objects each scope can name, for the scopes that have a list to choose from. */
export type ObjectsByScope = Partial<Record<ScopeName, ScopeObject[]>>;

/** The scope a role is assigned at, with its object if it names one. */
export interface Scope {
  /** Which scope, such as `global` or `group`. */
  name: ScopeName;
  object: ScopeObject | null;
  /** The object picked first for a plugin's scope that has a parent, such as a conversation's owner. */
  parent?: ScopeObject;
}

/** A user selected in a picker, by the id and name it needs. */
export type SelectedUser = Pick<UserSummary, "id" | "name">;

/** The type of assignee a role is given to: users or groups. */
export type AssigneeType = (typeof ASSIGNEE_TYPES)[number];

/** One step of giving a role. */
export type AssignmentStep = (typeof ASSIGNMENT_STEPS)[number];

/** The link that leaves the Assign role page: where Cancel and Done lead, and what Done says. */
export interface BackLink {
  /** Where Cancel and Done lead. */
  href: string;
  /** What Done says. */
  label: string;
}

/** The catalog key of a message in a role's history. */
export type RoleHistoryMessage = (typeof ROLE_HISTORY_MESSAGES)[number];

/** The catalog key of a message in a group's history. */
export type GroupHistoryMessage = (typeof GROUP_HISTORY_MESSAGES)[number];

/** How a change to a name or description reads in a history, and the names it fills in. */
export interface HistoryUpdateMessage {
  key: (typeof HISTORY_UPDATE_MESSAGES)[number];
  values?: { from: string; to: string };
}

/** One of the group page's tabs. */
export type GroupTab = (typeof GROUP_TABS)[number];
