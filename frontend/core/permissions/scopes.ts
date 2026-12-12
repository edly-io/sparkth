import {
  CORE_OBJECTLESS_SCOPES,
  type CoreObjectlessScopeName,
} from "@/core/permissions/permissions";

/** A scope as it is stored: its kind alone (`global`), or with its object (`plugin:openedx`). */
export function getStoredScope(scope: string, scopeObjectId: string | null): string {
  return scopeObjectId === null ? scope : `${scope}:${scopeObjectId}`;
}

/** Whether `scope` is a core scope that names no object, such as `global`. */
export function isObjectlessScope(scope: string): scope is CoreObjectlessScopeName {
  return CORE_OBJECTLESS_SCOPES.some((objectless) => objectless === scope);
}
