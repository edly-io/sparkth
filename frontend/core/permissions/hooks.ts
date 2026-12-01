import { useCallback, useEffect, useRef, useState } from "react";
import {
  checkPermissions,
  listPermissions,
  type PermissionCheckQuery,
} from "@/core/permissions/client";
import type { PermissionResponse } from "@/core/permissions/types";
import type { PermissionName } from "@/lib/permissions/names";

/** Where a permission check stands: still in flight, granted, or refused (including on error). */
export type Access = "checking" | "allowed" | "denied";

/**
 * Whether the signed-in user holds `permission`, for gating a page or panel, asked as a batch of
 * one. Goes back to `"checking"` whenever the token or check changes, and fails closed to
 * `"denied"` when the check errors.
 */
export function usePermissionCheck(
  token: string | null,
  permission: PermissionName,
  { scope, scopeObjectId }: { scope: string; scopeObjectId?: string },
): Access {
  const [access] = usePermissionChecks(token, [{ permission, scope, scopeObjectId }]);
  return access;
}

/**
 * Whether the signed-in user holds each of `checks`, answered by one request, for gating
 * several controls at once. Returns one `Access` per check, in order.
 *
 * Asks again only when the token or the checks' content changes, so an inline array is fine.
 * Goes back to `"checking"` on such a change, and fails closed, denying every check, when the
 * request errors.
 */
export function usePermissionChecks(
  token: string | null,
  checks: PermissionCheckQuery[],
): Access[] {
  // Keyed by content, not identity: a new array with the same checks must not ask again.
  const checksKey = JSON.stringify(checks);
  const [answers, setAnswers] = useState<Access[]>(() => checks.map(() => "checking"));

  useEffect(() => {
    const asked: PermissionCheckQuery[] = JSON.parse(checksKey);
    setAnswers(asked.map(() => "checking"));
    if (!token) return;
    let active = true;
    checkPermissions(token, asked)
      .then((allowed) => {
        if (active) setAnswers(allowed.map((granted) => (granted ? "allowed" : "denied")));
      })
      .catch((error: unknown) => {
        console.error("Permission checks failed:", error);
        if (active) setAnswers(asked.map(() => "denied"));
      });
    return () => {
      active = false;
    };
  }, [token, checksKey]);

  return answers;
}

/**
 * What the signed-in user may do with roles, answered by one request: create one, delete the role
 * `roleId`, change it and take it away from those it is assigned to, or delete roles in general
 * when no role is named. Creating needs `role.update` everywhere as well as `role.create`, since a
 * new role can start with permissions. Each is false until the answer arrives, and `canChange` and
 * `canRevoke` stay false when no role is named.
 */
export function useRoleAccess(
  token: string | null,
  roleId?: number,
): { canCreate: boolean; canChange: boolean; canDelete: boolean; canRevoke: boolean } {
  const scopeObjectId = roleId === undefined ? undefined : String(roleId);
  const checks: PermissionCheckQuery[] = [
    { permission: "role.create", scope: "global" },
    { permission: "role.update", scope: "global" },
    { permission: "role.delete", scope: "role", scopeObjectId },
  ];
  if (roleId !== undefined) {
    checks.push(
      { permission: "role.update", scope: "role", scopeObjectId },
      { permission: "role.revoke", scope: "role", scopeObjectId },
    );
  }
  const [
    createAllowed,
    changeAllAllowed,
    deleteAllowed,
    changeAllowed = false,
    revokeAllowed = false,
  ] = usePermissionChecks(token, checks).map((access) => access === "allowed");
  return {
    canCreate: createAllowed && changeAllAllowed,
    canChange: changeAllowed,
    canDelete: deleteAllowed,
    canRevoke: revokeAllowed,
  };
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
