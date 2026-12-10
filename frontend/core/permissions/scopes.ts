import { OBJECTLESS_SCOPES } from "@/core/permissions/constants";
import type { Scope } from "@/core/permissions/types";

/** A scope as it is stored: its kind alone (`global`), or with its object (`plugin:openedx`). */
export function getStoredScope(scope: string, scopeObjectId: string | null): string {
  return scopeObjectId === null ? scope : `${scope}:${scopeObjectId}`;
}

/** Whether `scope` is fully selected: a scope, with its object if it names one. */
export function isScopeSelected(scope: Scope | null): scope is Scope {
  return scope !== null && (scope.object !== null || OBJECTLESS_SCOPES.includes(scope.name));
}
