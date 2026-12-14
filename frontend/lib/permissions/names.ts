import type { CorePermissionName, PermissionScopeName } from "@/core/permissions/permissions";

/**
 * One entry per plugin that registers permissions, valued with the union of its permission
 * names. Empty here: each such plugin adds its entry from its own `permissions.d.ts`, which is
 * generated from the backend registry.
 */
export interface PluginPermissions {}

/**
 * Every permission name the backend registers, core and plugin. Typing a permission check's
 * argument against it turns a typo'd name, which would otherwise fail closed and silently (the
 * gated UI just never appears), into a compile error.
 */
export type PermissionName = CorePermissionName | PluginPermissions[keyof PluginPermissions];

/**
 * One entry per plugin that registers scopes, valued with the union of its scope names. Empty
 * here: each such plugin adds its entry from its own generated `permissions.d.ts`.
 */
export interface PluginScopes {}

/** Every scope name the backend registers, core and plugin. */
export type ScopeName = PermissionScopeName | PluginScopes[keyof PluginScopes];
