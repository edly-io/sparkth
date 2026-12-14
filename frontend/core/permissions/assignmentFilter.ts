import { parseQuery } from "@/core/components/ui/QueryFilterBar/queryFilter";
import { MAX_SEARCH_QUERY_LENGTH } from "@/core/permissions/constants";
import { PERMISSION_SCOPES } from "@/core/permissions/permissions";
import type { RoleResponse } from "@/core/permissions/types";

/** The filter key that narrows People & access by role, as in `role:admin`. */
export const ROLE_FILTER_KEY = "role";

/** The filter key that narrows People & access by where a role applies, as in `where:plugin`. */
export const SCOPE_FILTER_KEY = "where";

/** What a People & access query asks the assignments list for. */
export interface AssignmentFilters {
  /** The free words, which a person's name must all contain. */
  search: string;
  roleIds: number[];
  scopes: string[];
  /** Whether a filter names only roles or places that do not exist, so no one can match. */
  hasNoMatches: boolean;
}

/** A role's name as the role filter writes it: lowercase, with spaces and commas as underscores. */
export function getRoleFilterValue(name: string): string {
  return name.toLowerCase().replace(/[\s,]+/g, "_");
}

/** The search, roles and places a People & access query names; `roles` are the roles it can name. */
export function getAssignmentFilters(
  query: string,
  roles: Pick<RoleResponse, "id" | "name">[],
): AssignmentFilters {
  const { words: searchWords, filters } = parseQuery(query, [ROLE_FILTER_KEY, SCOPE_FILTER_KEY]);
  const roleValues = filters.get(ROLE_FILTER_KEY);
  const scopeValues = filters.get(SCOPE_FILTER_KEY);
  const roleIds = roles
    .filter((role) => roleValues?.has(getRoleFilterValue(role.name)))
    .map((role) => role.id);
  const scopes = PERMISSION_SCOPES.filter((scope) => scopeValues?.has(scope));
  return {
    search: searchWords.join(" ").slice(0, MAX_SEARCH_QUERY_LENGTH),
    roleIds,
    scopes,
    hasNoMatches:
      (roleValues !== undefined && roleIds.length === 0) ||
      (scopeValues !== undefined && scopes.length === 0),
  };
}
