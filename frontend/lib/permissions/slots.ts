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

/**
 * A scope a plugin declares, and how to pick one of its objects. A scope with a parent lists the
 * picked parent's objects. One without a parent sits under global and lists every object.
 */
export type PluginPermissionScope = {
  name: PluginScopes[keyof PluginScopes];
  /** Says what the scope covers, shown under its name. */
  description?: ComponentType;
  /** Labels the field that picks one of the scope's objects, such as "Which course". */
  useObjectLabel: () => string;
} & (
  | {
      /** The scope whose object is picked first. */
      parent: Exclude<PermissionScopeName, ObjectlessPermissionScopeName>;
      /** Lists the picked parent's objects. A nameless object has an empty name. */
      listObjects: (token: string, parentId: string) => Promise<ScopeObject[]>;
    }
  | {
      parent?: never;
      /** Lists every object. A nameless object has an empty name. */
      listObjects: (token: string) => Promise<ScopeObject[]>;
    }
);

/** Each plugin's scopes, set by the plugin under its name. */
export const PLUGIN_PERMISSION_SCOPES: Slot<PluginPermissionScope> = new Map();
