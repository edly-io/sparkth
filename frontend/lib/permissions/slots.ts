/**
 * The slot through which a plugin registers the scopes it declares.
 *
 * A plugin sets one entry for each of its scopes, under its name. The permissions pages read the
 * slot to offer those scopes and their objects, so they know nothing about any plugin.
 */

import type { PermissionScopeName } from "@/core/permissions/permissions";
import type { ScopeObject } from "@/core/permissions/types";
import type { PluginScopes } from "@/lib/permissions/names";
import type { Slot } from "@/lib/slots";

/** A plugin scope whose objects are listed on their own, such as every course. */
export interface PluginPermissionScope {
  name: PluginScopes[keyof PluginScopes];
  /** Lists the objects to pick from. An object with no name of its own has an empty one. */
  listObjects: (token: string) => Promise<ScopeObject[]>;
}

/** A plugin scope whose objects belong to an object of another scope. */
export interface ChildPluginPermissionScope {
  name: PluginScopes[keyof PluginScopes];
  /** The scope whose object is picked first, such as the user who owns a conversation. */
  parent: PermissionScopeName;
  /** Lists the objects of the picked parent. An object with no name of its own has an empty one. */
  listObjects: (token: string, parentId: string) => Promise<ScopeObject[]>;
}

/** Each plugin's scopes, set by the plugin under its name. */
export const PLUGIN_PERMISSION_SCOPES: Slot<PluginPermissionScope | ChildPluginPermissionScope> =
  new Map();
