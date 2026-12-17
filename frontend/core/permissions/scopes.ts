import {
  OBJECTLESS_PERMISSION_SCOPES,
  type ObjectlessPermissionScopeName,
} from "@/core/permissions/permissions";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import { displayNameOf } from "@/core/plugins/metadata";
import type { PluginState } from "@/core/plugins/types";
import type {
  GroupResponse,
  ObjectsByScope,
  PermissionResponse,
  RoleResponse,
  Scope,
} from "@/core/permissions/types";
import type { ScopeName } from "@/lib/permissions/names";

/** A scope as it is stored: its kind alone (`global`), or with its object (`plugin:openedx`). */
export function getStoredScope(scope: string, scopeObjectId: string | null): string {
  return scopeObjectId === null ? scope : `${scope}:${scopeObjectId}`;
}

/** Whether `scope` is fully selected: a scope, with its object if it names one. */
export function isScopeSelected(scope: Scope | null): scope is Scope {
  return scope !== null && (scope.object !== null || isObjectlessScope(scope.name));
}

/** Whether `scope` is a core scope that names no object, such as `global`. */
export function isObjectlessScope(scope: string): scope is ObjectlessPermissionScopeName {
  return OBJECTLESS_PERMISSION_SCOPES.some((objectless) => objectless === scope);
}

/**
 * The scopes offered for `role`, in alphabetical order: every scope at least one of its permissions
 * can be granted at.
 */
export function getRoleScopes(role: RoleResponse, permissions: PermissionResponse[]): ScopeName[] {
  // The API names only registered scopes; `make test.frontend.api` keeps the generated names current.
  const scopes = permissions
    .filter((permission) => role.permissions.includes(permission.name))
    .flatMap((permission) => permission.scopes as ScopeName[]);
  return [...new Set(scopes)].sort();
}

/** The groups, roles and plugins a scope can name, leaving out the plugins when they failed to load. */
export function getObjectsByScope(
  groups: GroupResponse[],
  roles: RoleResponse[],
  plugins: PluginState[] | null,
): ObjectsByScope {
  return {
    group: groups.map((group) => ({ id: String(group.id), name: group.name })),
    role: roles.map((role) => ({ id: String(role.id), name: formatRoleName(role.name) })),
    ...(plugins && {
      plugin: plugins.map((plugin) => ({ id: plugin.plugin_name, name: displayNameOf(plugin) })),
    }),
  };
}
