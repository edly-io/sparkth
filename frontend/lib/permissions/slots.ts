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
  /**
   * The scope whose object is picked first, such as the user who owns a conversation. A scope
   * under global has none.
   */
  parent?: Exclude<PermissionScopeName, ObjectlessPermissionScopeName>;
  /** Says what the scope covers, in the reader's language. Shown under the scope's name. */
  description?: ComponentType;
  /**
   * Lists the objects to pick from: the picked parent's, or every object when the scope has no parent.
   * An object with no name of its own has an empty one.
   */
  listObjects: (token: string, parentId?: string) => Promise<ScopeObject[]>;
}

/** Each plugin's scopes, set by the plugin under its name. */
export const PLUGIN_PERMISSION_SCOPES: Slot<PluginPermissionScope> = new Map();
