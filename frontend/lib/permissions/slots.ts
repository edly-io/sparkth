/**
 * The slot through which a plugin registers the scopes it declares.
 *
 * A plugin sets one entry for each of its scopes, under its name. The permissions pages read the
 * slot to offer those scopes and their objects, so they know nothing about any plugin.
 */

import type { ComponentType } from "react";

import type {
  ObjectlessPermissionScopeName,
  PermissionScopeName,
} from "@/core/permissions/permissions";
import type { ScopeObject } from "@/core/permissions/types";
import type { PluginScopes } from "@/lib/permissions/names";
import type { Slot } from "@/lib/slots";

/** A scope a plugin declares, and how to pick one of its objects. */
export interface PluginPermissionScope {
  name: PluginScopes[keyof PluginScopes];
  /** The scope whose object is picked first. Left out for a scope under global. */
  parent?: Exclude<PermissionScopeName, ObjectlessPermissionScopeName>;
  /** Says what the scope covers, shown under its name. */
  description?: ComponentType;
  /** Lists the picked parent's objects, or every object with no parent. A nameless object has an empty name. */
  listObjects: (token: string, parentId?: string) => Promise<ScopeObject[]>;
}

/** Each plugin's scopes, set by the plugin under its name. */
export const PLUGIN_PERMISSION_SCOPES: Slot<PluginPermissionScope> = new Map();
