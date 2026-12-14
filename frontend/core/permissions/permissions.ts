// Generated from the backend permission and scope registries by `make frontend.build.api`. Do not edit.

/** Every permission name that core registers. */
export type CorePermissionName =
  | "analytics.read"
  | "audit.read"
  | "email.whitelist.create"
  | "email.whitelist.delete"
  | "email.whitelist.read"
  | "file.upload"
  | "group.create"
  | "group.delete"
  | "group.member.add"
  | "group.member.remove"
  | "group.read"
  | "group.update"
  | "llm.config.create"
  | "llm.config.delete"
  | "llm.config.read"
  | "llm.config.update"
  | "permission.read"
  | "plugin.manage"
  | "plugin.use"
  | "role.assign"
  | "role.create"
  | "role.delete"
  | "role.read"
  | "role.revoke"
  | "role.update"
  | "user.read";

/** Every scope name that core registers. */
export const PERMISSION_SCOPES = [
  "global",
  "group",
  "plugin",
  "role",
  "user",
  "whitelist",
] as const;

/** A scope name that core registers. */
export type PermissionScopeName = (typeof PERMISSION_SCOPES)[number];

/** Every scope core registers that names no object. */
export const OBJECTLESS_PERMISSION_SCOPES = [
  "global",
  "whitelist",
] as const;

/** A scope core registers that names no object. */
export type ObjectlessPermissionScopeName = (typeof OBJECTLESS_PERMISSION_SCOPES)[number];
