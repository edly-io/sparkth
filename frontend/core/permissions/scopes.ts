import {
  CORE_OBJECTLESS_SCOPES,
  CORE_SCOPES,
  type CoreObjectlessScopeName,
  type CoreScopeName,
} from "@/core/permissions/permissions";

/** A scope as it is stored: its kind alone (`global`), or with its object (`plugin:openedx`). */
export function getStoredScope(scope: string, scopeObjectId: string | null): string {
  return scopeObjectId === null ? scope : `${scope}:${scopeObjectId}`;
}

/** Whether `scope` is a scope core registers, not one a plugin declares. */
export function isCoreScope(scope: string): scope is CoreScopeName {
  return CORE_SCOPES.some((core) => core === scope);
}

/** Whether `scope` is a core scope that names no object, such as `global`. */
export function isObjectlessScope(scope: string): scope is CoreObjectlessScopeName {
  return CORE_OBJECTLESS_SCOPES.some((objectless) => objectless === scope);
}
