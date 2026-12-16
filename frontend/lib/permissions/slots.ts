/**
 * The slot through which a plugin says how to pick an object of a scope it declares.
 *
 * A plugin sets one `ScopeObjectSource` for each of its scopes, under its name. The permissions
 * pages read the slot to offer the scope's objects, so they know nothing about any plugin.
 */

import type { PermissionScopeName } from "@/core/permissions/permissions";
import type { ScopeObject } from "@/core/permissions/types";
import type { PluginScopes } from "@/lib/permissions/names";
import type { Slot } from "@/lib/slots";

/** How to pick an object of one plugin scope. */
export interface ScopeObjectSource {
  scope: PluginScopes[keyof PluginScopes];
  /** The scope whose object is picked first, such as the user who owns a conversation. */
  parent: PermissionScopeName;
  /** Lists the objects of the picked parent. An object with no name of its own has an empty one. */
  listObjects: (token: string, parentId: string) => Promise<ScopeObject[]>;
}

/** Each plugin's scope object sources, set by the plugin under its name. */
export const SCOPE_OBJECT_SOURCES: Slot<ScopeObjectSource> = new Map();
