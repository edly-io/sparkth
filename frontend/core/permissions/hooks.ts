import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { listPermissions } from "@/core/permissions/client";
import {
  SEARCH_DELAY_MS,
  MAX_USER_SEARCH_RESULTS,
  MIN_SEARCH_QUERY_LENGTH,
  SCOPES,
} from "@/core/permissions/constants";
import { ASSIGN_ROLE_CHECKS, ASSIGNEE_READ_CHECKS } from "@/core/permissions/section";
import type { PermissionResponse } from "@/core/permissions/types";
import { listUsers, type UserSummary } from "@/core/users/client";
import type { PermissionCheckQuery } from "@/lib/permissions/client";
import { usePermissionChecks } from "@/lib/permissions/hooks";

/** The whole-number id the query string gives for `name`, or null when it gives none. */
export function useIdParam(name: string): number | null {
  const id = Number(useSearchParams()?.get(name));
  return Number.isInteger(id) && id > 0 ? id : null;
}

/** The name each role check's answer is read with. */
type RoleCheckName = "create" | "changeAll" | "delete" | "change" | "revoke" | "assign";

/**
 * What the signed-in user may do with roles, asked in one request: create a role, and change,
 * revoke, assign or delete the role `roleId` (or delete roles in general when none is named).
 * Creating also needs `role.update` everywhere, since a new role can start with permissions, and
 * assigning needs reading the users and groups it goes to. All are false until the answer arrives.
 */
export function useRoleAccess(
  token: string | null,
  roleId?: number,
): {
  canCreate: boolean;
  canChange: boolean;
  canDelete: boolean;
  canRevoke: boolean;
  canAssign: boolean;
} {
  const scopeObjectId = roleId === undefined ? undefined : String(roleId);
  const checks: Partial<Record<RoleCheckName, PermissionCheckQuery>> = {
    create: { permission: "role.create", scope: "global" },
    changeAll: { permission: "role.update", scope: "global" },
    delete: { permission: "role.delete", scope: "role", scopeObjectId },
  };
  if (roleId !== undefined) {
    checks.change = { permission: "role.update", scope: "role", scopeObjectId };
    checks.revoke = { permission: "role.revoke", scope: "role", scopeObjectId };
    checks.assign = { permission: "role.assign", scope: "role", scopeObjectId };
  }
  const names = Object.keys(checks);
  const assigneeReads = roleId === undefined ? [] : ASSIGNEE_READ_CHECKS;
  const answers = usePermissionChecks(token, [...Object.values(checks), ...assigneeReads]);
  // An answer is found by its check's name, so adding a check cannot shift the others.
  const isAllowed = (name: RoleCheckName) => answers[names.indexOf(name)] === "allowed";
  const mayReadAssignees = answers.slice(names.length).every((access) => access === "allowed");
  return {
    canCreate: isAllowed("create") && isAllowed("changeAll"),
    canChange: isAllowed("change"),
    canDelete: isAllowed("delete"),
    canRevoke: isAllowed("revoke"),
    canAssign: isAllowed("assign") && mayReadAssignees,
  };
}

/** Whether the signed-in user may open the Assign role page; false until the answer arrives. */
export function useCanAssignRoles(token: string | null): boolean {
  return usePermissionChecks(token, ASSIGN_ROLE_CHECKS).every((access) => access === "allowed");
}

/** Where the full permission list stands: not asked for yet, in flight, failed, or loaded. */
export type PermissionListState =
  | { status: "idle" | "loading" | "failed" }
  | { status: "loaded"; permissions: PermissionResponse[] };

/**
 * Every declared permission, loaded the first time `load` is called with a token; idle until then.
 * Later calls do nothing once the list is loading or loaded, so a caller can call `load` whenever it
 * needs the list; after a failure, the next call asks again.
 */
export function usePermissionList(token: string | null): {
  permissionList: PermissionListState;
  load: () => void;
} {
  const [permissionList, setPermissionList] = useState<PermissionListState>({ status: "idle" });
  // A ref, not the state: two calls before a re-render must still ask once.
  const requested = useRef(false);

  const load = useCallback(() => {
    if (requested.current || !token) return;
    requested.current = true;
    setPermissionList({ status: "loading" });
    listPermissions(token)
      .then((permissions) => setPermissionList({ status: "loaded", permissions }))
      .catch((error: unknown) => {
        console.error("Loading the permissions failed:", error);
        requested.current = false;
        setPermissionList({ status: "failed" });
      });
  }, [token]);

  return { permissionList, load };
}

/** The part of a list one page asks for: `limit` entries, skipping the first `offset`. */
export interface PageRequest {
  limit: number;
  offset: number;
}

/** Where a list loaded a page at a time stands; `more` says how loading the next page went. */
export type PagedListState<T> =
  | { status: "loading" | "failed" }
  | { status: "loaded"; entries: T[]; hasNextPage: boolean; more: "idle" | "loading" | "failed" };

/**
 * A list loaded `pageSize` entries at a time: the first page once there is a token, the next on
 * `loadMore`, which resolves to the first entry it added, or null when it added none. `remove`
 * takes one entry off the list. Loads again from the start when `load` changes, so pass a stable
 * function.
 */
export function usePagedList<T>(
  token: string | null,
  load: (token: string, page: PageRequest) => Promise<T[]>,
  pageSize: number,
): {
  list: PagedListState<T>;
  loadMore: () => Promise<T | null>;
  remove: (entry: T) => void;
} {
  const [list, setList] = useState<PagedListState<T>>({ status: "loading" });

  // Asks for one entry more than a page shows: getting it means there is another page.
  const loadPage = useCallback(
    async (activeToken: string, shown: T[]): Promise<PagedListState<T>> => {
      const page = await load(activeToken, { limit: pageSize + 1, offset: shown.length });
      return {
        status: "loaded",
        entries: [...shown, ...page.slice(0, pageSize)],
        hasNextPage: page.length > pageSize,
        more: "idle",
      };
    },
    [load, pageSize],
  );

  useEffect(() => {
    setList({ status: "loading" });
    if (!token) return;
    let active = true;
    loadPage(token, [])
      .then((loaded) => {
        if (active) setList(loaded);
      })
      .catch((error: unknown) => {
        console.error("Loading the list failed:", error);
        if (active) setList({ status: "failed" });
      });
    return () => {
      active = false;
    };
  }, [token, loadPage]);

  const loadMore = async () => {
    if (list.status !== "loaded" || !token) throw new Error("The list is not loaded");
    const loading: PagedListState<T> = { ...list, more: "loading" };
    setList(loading);
    // Applies the outcome only while this request is still the one on show, so a page arriving
    // after the list was loaded afresh changes nothing.
    const finish = (next: PagedListState<T>) =>
      setList((current) => (current === loading ? next : current));
    try {
      const next = await loadPage(token, list.entries);
      finish(next);
      return next.status === "loaded" ? (next.entries[list.entries.length] ?? null) : null;
    } catch (error) {
      console.error("Loading more of the list failed:", error);
      finish({ ...list, more: "failed" });
      return null;
    }
  };

  // A page still on its way was asked for from the old length, so it is dropped with the entry.
  const remove = (entry: T) =>
    setList((current) =>
      current.status === "loaded"
        ? { ...current, entries: current.entries.filter((shown) => shown !== entry), more: "idle" }
        : current,
    );

  return { list, loadMore, remove };
}

/** Gives the name people read for a scope; one without a name, such as a plugin's own, as it is. */
export function useScopeLabel(): (scope: string) => string {
  const t = useTranslations("permissions.people");
  return (scope) => {
    const named = SCOPES.find((known) => known === scope);
    return named ? t(`scopes.${named}`) : scope;
  };
}

/** Where a users search stands, with the last users it found and the text they were found for. */
interface UserSearchAnswer {
  status: "idle" | "loading" | "loaded" | "failed";
  users: UserSummary[];
  identifier: string;
}

/** A search for users by name, username or email, sent once the typing pauses. */
export function useUserSearch(token: string | null): {
  search: string;
  setSearch: (search: string) => void;
  matching: UserSummary[];
  /** The server has answered for the text now searched. */
  isAnswered: boolean;
  isLoading: boolean;
  /** The search for the text now searched failed. */
  hasFailed: boolean;
} {
  const [search, setSearch] = useState("");
  const [answer, setAnswer] = useState<UserSearchAnswer>({
    status: "idle",
    users: [],
    identifier: "",
  });
  const identifier = search.trim();
  const isSearching = identifier.length >= MIN_SEARCH_QUERY_LENGTH;

  useEffect(() => {
    if (!token || !isSearching) return;
    let active = true;
    const timer = setTimeout(() => {
      // The last users found stay listed until the answer comes.
      setAnswer((current) => ({ ...current, status: "loading" }));
      listUsers(token, { identifier, limit: MAX_USER_SEARCH_RESULTS })
        .then((users) => {
          if (active) setAnswer({ status: "loaded", users, identifier });
        })
        .catch((error: unknown) => {
          console.error("Searching users failed:", error);
          if (active) setAnswer({ status: "failed", users: [], identifier });
        });
    }, SEARCH_DELAY_MS);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [token, identifier, isSearching]);

  return {
    search,
    setSearch,
    matching: isSearching ? answer.users : [],
    isAnswered: answer.status === "loaded" && answer.identifier === identifier,
    isLoading: isSearching && answer.status === "loading",
    hasFailed: answer.status === "failed" && answer.identifier === identifier,
  };
}

/**
 * The search text of a picker over options already loaded, and the options whose text contains it,
 * ignoring case and spaces around the search.
 */
export function useOptionFilter<T>(
  options: readonly T[],
  getText: (option: T) => string,
): { search: string; setSearch: (search: string) => void; matching: T[] } {
  const [search, setSearch] = useState("");
  const searchText = search.trim().toLocaleLowerCase();
  const matching = options.filter((option) =>
    getText(option).toLocaleLowerCase().includes(searchText),
  );
  return { search, setSearch, matching };
}
