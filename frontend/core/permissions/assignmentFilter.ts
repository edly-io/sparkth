import { parseQuery } from "@/core/components/ui/QueryFilterBar/queryFilter";
import { MAX_ASSIGNMENT_SEARCH_LENGTH, SCOPES } from "@/core/permissions/constants";
import type { RoleResponse } from "@/core/permissions/types";

/** The filter key that narrows People & access by role, as in `role:admin`. */
export const ROLE_FILTER_KEY = "role";

/** The filter key that narrows People & access by where a role applies, as in `where:plugin`. */
export const WHERE_FILTER_KEY = "where";

/** What a People & access query asks the assignments list for. */
export interface AssignmentFilters {
  /** The free words, which a person's name must all contain. */
  search: string;
  roleIds: number[];
  scopes: string[];
  /** Whether the query filters by role, whether or not it names one that exists. */
  filtersByRole: boolean;
  /** Whether a filter names only roles or places that do not exist, so no one can match. */
  matchesNobody: boolean;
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
  const { words: searchWords, filters } = parseQuery(query, [ROLE_FILTER_KEY, WHERE_FILTER_KEY]);
  const roleValues = filters.get(ROLE_FILTER_KEY);
  const whereValues = filters.get(WHERE_FILTER_KEY);
  const roleIds = roles
    .filter((role) => roleValues?.has(getRoleFilterValue(role.name)))
    .map((role) => role.id);
  const scopes = SCOPES.filter((scope) => whereValues?.has(scope));
  return {
    search: searchWords.join(" ").slice(0, MAX_ASSIGNMENT_SEARCH_LENGTH),
    roleIds,
    scopes,
    filtersByRole: roleValues !== undefined,
    matchesNobody:
      (roleValues !== undefined && roleIds.length === 0) ||
      (whereValues !== undefined && scopes.length === 0),
  };
}
