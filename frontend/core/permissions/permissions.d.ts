// Generated from the backend permission registry by `make frontend.build.api`. Do not edit.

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
export type CoreScopeName =
  | "global"
  | "group"
  | "plugin"
  | "role"
  | "user"
  | "whitelist";
