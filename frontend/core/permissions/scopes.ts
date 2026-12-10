import type { Scope } from "@/core/permissions/types";

/** A scope as it is stored: its kind alone (`global`), or with its object (`plugin:openedx`). */
export function getStoredScope(scope: string, scopeObjectId: string | null): string {
  return scopeObjectId === null ? scope : `${scope}:${scopeObjectId}`;
}

/** The scopes that name no object, such as the whole platform; a new one is added here too. */
const OBJECTLESS_SCOPES: readonly string[] = ["global", "whitelist"];

/** Whether a role can be assigned at `scope`: one is chosen, with its object if it names one. */
export function isScopeComplete(scope: Scope | null): scope is Scope {
  return scope !== null && (scope.object !== null || OBJECTLESS_SCOPES.includes(scope.name));
}
