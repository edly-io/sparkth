import type { Scope, ScopeChoice } from "@/core/permissions/types";

/** A scope as it is stored: its kind alone (`global`), or with its object (`plugin:openedx`). */
export function getStoredScope(scope: string, scopeObjectId: string | null): string {
  return scopeObjectId === null ? scope : `${scope}:${scopeObjectId}`;
}

/** The scopes that name no object, such as the whole platform; a new one is added here too. */
const OBJECTLESS_SCOPES: readonly Scope[] = ["global", "whitelist"];

/** Whether a role can be assigned at `choice`: a scope is chosen, with its object if it names one. */
export function isScopeComplete(choice: ScopeChoice | null): choice is ScopeChoice {
  return choice !== null && (choice.object !== null || OBJECTLESS_SCOPES.includes(choice.scope));
}
