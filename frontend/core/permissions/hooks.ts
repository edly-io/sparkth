import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { listPermissions } from "@/core/permissions/client";
import { PERMISSION_SCOPES } from "@/core/permissions/permissions";
import { ASSIGNEE_READ_CHECKS } from "@/core/permissions/section";
import type { PermissionResponse, ScopeObject } from "@/core/permissions/types";
import type { PermissionCheckQuery } from "@/lib/permissions/client";
import { usePermissionChecks } from "@/lib/permissions/hooks";
import type { PluginPermissionScope } from "@/lib/permissions/slots";
import { ApiRequestError, isForbiddenError, isNotFoundError } from "@/lib/api/errors";

/**
 * What the signed-in user may do with roles, and with the role `roleId` when one is named.
 * The answers about one role stay false when none is named. All are false until the answer arrives.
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
  const checks: PermissionCheckQuery[] = [
    { permission: "role.create", scope: "global" },
    // Creating needs this too, since a new role can start with permissions.
    { permission: "role.update", scope: "global" },
    { permission: "role.delete", scope: "role", scopeObjectId },
  ];
  if (roleId !== undefined) {
    checks.push(
      { permission: "role.update", scope: "role", scopeObjectId },
      { permission: "role.revoke", scope: "role", scopeObjectId },
      { permission: "role.assign", scope: "role", scopeObjectId },
      ...ASSIGNEE_READ_CHECKS,
    );
  }
  const [
    createAllowed,
    changeAllAllowed,
    deleteAllowed,
    changeAllowed = false,
    revokeAllowed = false,
    assignAllowed = false,
    ...assigneeReads
  ] = usePermissionChecks(token, checks).map((access) => access === "allowed");
  return {
    canCreate: createAllowed && changeAllAllowed,
    canChange: changeAllowed,
    canDelete: deleteAllowed,
    canRevoke: revokeAllowed,
    // The Assign role page also needs to read the users and groups it is given to.
    canAssign: assignAllowed && assigneeReads.every(Boolean),
  };
}

/**
 * What the signed-in user may do with a group.
 *
 * Adding members and assigning roles also need reading users. Every answer is false until the checks are
 * answered, and nothing is asked without a token or a group.
 *
 * @param token The access token of the signed-in user.
 * @param groupId The group to answer for, or null when there is none.
 * @returns Whether the user may take each action on the group.
 */
export function useGroupAccess(
  token: string | null,
  groupId: number | null,
): {
  /** Whether the user may edit the group's name and description. */
  canEdit: boolean;
  /** Whether the user may delete the group. */
  canDelete: boolean;
  /** Whether the user may remove a member from the group. */
  canRemoveMembers: boolean;
  /** Whether the user may add members to the group, which also needs reading users. */
  canAddMembers: boolean;
  /** Whether the user may revoke a role the group holds. */
  canRevokeRoles: boolean;
  /** Whether the user may assign the group a role, which also needs reading users. */
  canAssignRoles: boolean;
  /** Whether the user may see the group's history. */
  canReadHistory: boolean;
} {
  const groupScope = { scope: "group", scopeObjectId: String(groupId) };
  const [
    editAllowed,
    deleteAllowed,
    removeMembersAllowed,
    addMembersAllowed,
    readUsersAllowed,
    revokeRolesAllowed,
    assignRolesAllowed,
    readHistoryAllowed,
  ] = usePermissionChecks(groupId === null ? null : token, [
    { permission: "group.update", ...groupScope },
    { permission: "group.delete", ...groupScope },
    { permission: "group.member.remove", ...groupScope },
    { permission: "group.member.add", ...groupScope },
    { permission: "user.read", scope: "user" },
    { permission: "role.revoke", scope: "role" },
    { permission: "role.assign", scope: "role" },
    { permission: "audit.read", scope: "global" },
  ]).map((access) => access === "allowed");
  return {
    canEdit: editAllowed,
    canDelete: deleteAllowed,
    canRemoveMembers: removeMembersAllowed,
    // The Add members dialog and the Assign role page both search users.
    canAddMembers: addMembersAllowed && readUsersAllowed,
    canRevokeRoles: revokeRolesAllowed,
    canAssignRoles: assignRolesAllowed && readUsersAllowed,
    canReadHistory: readHistoryAllowed,
  };
}

/** Where the list of a plugin scope's objects stands: not asked for yet, in flight, failed, or loaded. */
export type ScopeObjectListState =
  | { status: "idle" | "loading" | "failed" }
  | { status: "loaded"; objects: ScopeObject[] };

/** The request for `pluginScope`'s objects, or null while the scope's parent is not picked yet. */
function requestScopeObjects(
  pluginScope: PluginPermissionScope,
  parentId: string | undefined,
  token: string,
): Promise<ScopeObject[]> | null {
  if (pluginScope.parent === undefined) return pluginScope.listObjects(token);
  return parentId === undefined ? null : pluginScope.listObjects(token, parentId);
}

/**
 * The objects of `pluginScope` to pick from: those of the parent `parentId`, or all of them when the
 * scope has no parent. Idle until there is a token and, for a scope with a parent, a parent.
 */
export function useScopeObjectList(
  pluginScope: PluginPermissionScope,
  parentId: string | undefined,
  token: string | null,
): ScopeObjectListState {
  const [list, setList] = useState<ScopeObjectListState>({ status: "idle" });

  useEffect(() => {
    const request = token ? requestScopeObjects(pluginScope, parentId, token) : null;
    if (request === null) {
      setList({ status: "idle" });
      return;
    }
    // An answer for an earlier parent is dropped.
    let active = true;
    setList({ status: "loading" });
    request
      .then((objects) => {
        if (active) setList({ status: "loaded", objects });
      })
      .catch((error: unknown) => {
        console.error(`Loading the ${pluginScope.name} objects failed:`, error);
        if (active) setList({ status: "failed" });
      });
    return () => {
      active = false;
    };
  }, [pluginScope, parentId, token]);

  return list;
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
 * `loadMore`, which resolves to the first entry it added, or null when it added none. `load` gets
 * the page to ask for and the entries already shown. `remove` takes one entry off the list. Loads
 * again from the start when `load` or `reloadKey` changes, so pass a stable function.
 */
export function usePagedList<T>(
  token: string | null,
  load: (token: string, page: PageRequest, shown: T[]) => Promise<T[]>,
  pageSize: number,
  reloadKey?: number,
): {
  list: PagedListState<T>;
  loadMore: () => Promise<T | null>;
  remove: (entry: T) => void;
} {
  const [list, setList] = useState<PagedListState<T>>({ status: "loading" });

  // Asks for one entry more than a page shows: getting it means there is another page.
  const loadPage = useCallback(
    async (activeToken: string, shown: T[]): Promise<PagedListState<T>> => {
      const page = await load(activeToken, { limit: pageSize + 1, offset: shown.length }, shown);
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
  }, [token, loadPage, reloadKey]);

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

/** Gives the name people read for a scope; one without a name, such as a plugin's own, capitalised. */
export function useScopeLabel(): (scope: string) => string {
  const t = useTranslations("permissions.people");
  return (scope) => {
    const named = PERMISSION_SCOPES.find((known) => known === scope);
    return named ? t(`scopes.${named}`) : scope.charAt(0).toLocaleUpperCase() + scope.slice(1);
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

/**
 * Submits a form that names a role or a group. `handleSubmit(save)` runs `save` instead of submitting
 * the page; a taken name shows `nameTaken` as `nameError`, and any other failure sets `failed`.
 * `submitting` stays true once `save` succeeds, so the form can't be sent again while it closes.
 */
export function useFormSubmit(nameTaken: string): {
  submitting: boolean;
  nameError: string | undefined;
  failed: boolean;
  handleSubmit: (save: () => Promise<void>) => (event: FormEvent) => Promise<void>;
} {
  const [submitting, setSubmitting] = useState(false);
  const [nameError, setNameError] = useState<string>();
  const [failed, setFailed] = useState(false);

  const handleSubmit = (save: () => Promise<void>) => async (event: FormEvent) => {
    event.preventDefault();
    setSubmitting(true);
    setNameError(undefined);
    setFailed(false);
    try {
      await save();
    } catch (error) {
      if (error instanceof ApiRequestError && error.status === 409) {
        setNameError(nameTaken);
      } else {
        console.error("Saving the form failed:", error);
        setFailed(true);
      }
      // Only a failure ends the submit: after a save the form closes, and must not be sent twice.
      setSubmitting(false);
    }
  };

  return { submitting, nameError, failed, handleSubmit };
}

/** Where loading one item stands: "missing" when there is no such item to show. */
export type LoadByIdState<T> =
  | { status: "loading" | "missing" | "failed" }
  | { status: "loaded"; value: T };

/**
 * Loads the item `id` with `load` and the signed-in user's `token`, again whenever any of them
 * changes. The item is missing when `id` is null, when it does not exist and when the user may not
 * read it; any other failure is logged under `label`, the item's name in the log, and reported as
 * failed. `update` changes whichever item is loaded when it runs, so after a save check it is still
 * the one saved.
 * Pass a `load` that stays the same between renders, such as a client function.
 */
export function useLoadById<T>(
  token: string | null,
  id: number | null,
  load: (token: string, id: number) => Promise<T>,
  label: string,
): { state: LoadByIdState<T>; update: (next: (value: T) => T) => void } {
  const [state, setState] = useState<LoadByIdState<T>>({ status: "loading" });

  useEffect(() => {
    if (id === null) {
      setState({ status: "missing" });
      return;
    }
    setState({ status: "loading" });
    if (!token) return;
    let active = true;
    load(token, id)
      .then((value) => {
        if (active) setState({ status: "loaded", value });
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (isNotFoundError(error) || isForbiddenError(error)) {
          setState({ status: "missing" });
          return;
        }
        console.error(`Loading ${label} ${id} failed:`, error);
        setState({ status: "failed" });
      });
    return () => {
      active = false;
    };
  }, [token, id, load, label]);

  const update = useCallback(
    (next: (value: T) => T) =>
      setState((current) =>
        current.status === "loaded" ? { status: "loaded", value: next(current.value) } : current,
      ),
    [],
  );

  return { state, update };
}

/**
 * Moves focus to a row or other element by its key, such as the row beside one just removed. Does
 * nothing when no element has that key.
 */
export function useFocusByKey(): {
  getRef: (key: string) => (element: HTMLElement | null) => void;
  focus: (key: string) => void;
} {
  const elements = useRef(new Map<string, HTMLElement>());
  const [focusKey, setFocusKey] = useState<string | null>(null);

  useEffect(() => {
    if (focusKey === null) return;
    elements.current.get(focusKey)?.focus();
    setFocusKey(null);
  }, [focusKey]);

  const getRef = useCallback(
    (key: string) => (element: HTMLElement | null) => {
      if (element) elements.current.set(key, element);
      else elements.current.delete(key);
    },
    [],
  );
  return { getRef, focus: setFocusKey };
}
