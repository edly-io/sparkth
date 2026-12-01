"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { ConfirmDialog } from "@/core/components/ui/ConfirmDialog";
import { Spinner } from "@/core/components/ui/Spinner";
import {
  listRoleGroupAssignments,
  listRoleUserAssignments,
  revokeRoleGroupAssignments,
  revokeRoleUserAssignments,
  type RoleAssignmentPageQuery,
} from "@/core/permissions/client";
import { ApiRequestError } from "@/lib/api";
import type {
  GroupRoleAssignmentResponse,
  UserRoleAssignmentResponse,
} from "@/core/permissions/types";
import { usePluginContext } from "@/core/plugins/context";
import { displayNameOf } from "@/core/plugins/metadata";

/** The key the "no one has this role" message takes focus under. */
const EMPTY_KEY = "empty";

/** How many groups, and how many people, the list shows before offering more. */
export const ASSIGNEES_PAGE_SIZE = 50;

/** One assignee of the role as the list shows it. */
interface Assignee {
  /** Unique in the list: a group's and a person's assignment can share an id. */
  key: string;
  assignmentId: number;
  name: string;
  /** The person's id and username; a group has neither. */
  userId: number | null;
  username: string | null;
  scope: string;
  scopeObjectId: string | null;
  /** Whether a person holds the role over their own records only. */
  appliesToOwnRecords: boolean;
  assignedAt: string;
}

function getGroupAssignee(assignment: GroupRoleAssignmentResponse): Assignee {
  return {
    key: `group-${assignment.id}`,
    assignmentId: assignment.id,
    name: assignment.group_name,
    userId: null,
    username: null,
    scope: assignment.scope,
    scopeObjectId: assignment.scope_object_id,
    appliesToOwnRecords: false,
    assignedAt: assignment.assigned_at,
  };
}

function getPersonAssignee(assignment: UserRoleAssignmentResponse): Assignee {
  return {
    key: `person-${assignment.id}`,
    assignmentId: assignment.id,
    name: assignment.name,
    userId: assignment.user_id,
    username: assignment.username,
    scope: assignment.scope,
    scopeObjectId: assignment.scope_object_id,
    appliesToOwnRecords:
      assignment.scope === "user" && assignment.scope_object_id === String(assignment.user_id),
    assignedAt: assignment.assigned_at,
  };
}

/**
 * A table of the groups, then the people, given the role `roleId`: who, where it applies and since
 * when. Each kind loads a page at a time. With `canRemove`, each row offers to take the role away,
 * after asking.
 */
export function RoleAssignees({ roleId, canRemove }: { roleId: number; canRemove: boolean }) {
  const t = useTranslations("permissions.roles.detail.assignees");
  const tRoles = useTranslations("permissions.roles");
  const format = useFormatter();
  const { token, user } = useAuth();
  const { plugins } = usePluginContext();
  const loadGroups = useCallback(
    async (activeToken: string, page: RoleAssignmentPageQuery) =>
      (await listRoleGroupAssignments(activeToken, roleId, page)).map(getGroupAssignee),
    [roleId],
  );
  const loadPeople = useCallback(
    async (activeToken: string, page: RoleAssignmentPageQuery) =>
      (await listRoleUserAssignments(activeToken, roleId, page)).map(getPersonAssignee),
    [roleId],
  );
  const groups = usePagedList(token, loadGroups, ASSIGNEES_PAGE_SIZE);
  const people = usePagedList(token, loadPeople, ASSIGNEES_PAGE_SIZE);
  const lists = [groups.list, people.list];
  const assignees = lists.flatMap((list) => (list.status === "loaded" ? list.entries : []));
  const rows = useRef(new Map<string, HTMLElement>());
  // The row to move focus to once it is shown: the first one a "show more" added, or the one
  // beside a row just removed.
  const [focusKey, setFocusKey] = useState<string | null>(null);

  useEffect(() => {
    if (focusKey === null) return;
    rows.current.get(focusKey)?.focus();
    setFocusKey(null);
  }, [focusKey]);

  const [removing, setRemoving] = useState<Assignee | null>(null);

  const confirmRemove = async (assignee: Assignee) => {
    if (!token) throw new Error("not signed in");
    const isGroup = assignee.username === null;
    const revoke = isGroup ? revokeRoleGroupAssignments : revokeRoleUserAssignments;
    try {
      await revoke(token, roleId, [assignee.assignmentId]);
    } catch (error) {
      // Someone else already took it away: the row goes all the same.
      if (!(error instanceof ApiRequestError && error.status === 404)) throw error;
    }
    const index = assignees.indexOf(assignee);
    const neighbour = assignees[index + 1] ?? assignees[index - 1];
    (isGroup ? groups : people).remove(assignee);
    setRemoving(null);
    setFocusKey(neighbour ? neighbour.key : EMPTY_KEY);
  };

  const showMore = async ({ loadMore }: typeof groups) => {
    const firstAdded = await loadMore();
    if (firstAdded) setFocusKey(firstAdded.key);
  };

  const formatPlugin = (pluginName: string) => {
    const plugin = plugins.find(({ plugin_name }) => plugin_name === pluginName);
    return plugin ? displayNameOf(plugin) : pluginName;
  };

  const formatWhere = ({ scope, scopeObjectId, appliesToOwnRecords }: Assignee) => {
    if (appliesToOwnRecords) return t("where.own");
    if (scopeObjectId === null) {
      // A scope kind with no name here, such as one a plugin declares, shows as it is stored.
      return scope === "global" || scope === "whitelist" ? t(`where.${scope}`) : scope;
    }
    switch (scope) {
      case "plugin":
        return t("where.plugin", { id: formatPlugin(scopeObjectId) });
      case "group":
      case "user":
      case "role":
        return t(`where.${scope}`, { id: scopeObjectId });
      default:
        return t("where.other", { scope, id: scopeObjectId });
    }
  };

  if (lists.some(({ status }) => status === "loading")) {
    return (
      <div role="status" aria-label={t("loading")} className="flex justify-center py-8">
        <Spinner size="md" />
      </div>
    );
  }

  const failed = lists.some(({ status }) => status === "failed");
  const moreFailed = lists.some((list) => list.status === "loaded" && list.more === "failed");
  const hasUnloadedAssignees = lists.some((list) => list.status === "loaded" && list.hasNextPage);

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">{t("intro")}</p>
      {groups.list.status === "failed" && <Alert severity="error">{t("groupsFailed")}</Alert>}
      {people.list.status === "failed" && <Alert severity="error">{t("peopleFailed")}</Alert>}
      {!failed && !hasUnloadedAssignees && assignees.length === 0 && (
        <p
          ref={(message) => {
            if (message) rows.current.set(EMPTY_KEY, message);
            else rows.current.delete(EMPTY_KEY);
          }}
          tabIndex={-1}
          className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground"
        >
          {t("empty")}
        </p>
      )}
      {assignees.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-border bg-card">
          <table aria-label={t("label")} className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-border bg-surface-variant/50 text-muted-foreground">
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("columns.assignee")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("columns.where")}
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  {t("columns.since")}
                </th>
                {canRemove && (
                  <th scope="col" className="px-4 py-3">
                    <span className="sr-only">{t("columns.actions")}</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {assignees.map((assignee) => (
                <tr
                  key={assignee.key}
                  ref={(row) => {
                    if (row) rows.current.set(assignee.key, row);
                    else rows.current.delete(assignee.key);
                  }}
                  tabIndex={-1}
                  className="border-b border-border last:border-b-0"
                >
                  <td className="px-4 py-3">
                    <p className="text-base font-medium text-foreground">{assignee.name}</p>
                    <p className="text-muted-foreground">
                      {assignee.username === null ? t("group") : `@${assignee.username}`}
                    </p>
                  </td>
                  <td className="px-4 py-3 text-foreground">{formatWhere(assignee)}</td>
                  <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">
                    {format.dateTime(new Date(assignee.assignedAt), { dateStyle: "medium" })}
                  </td>
                  {canRemove && (
                    <td className="px-4 py-3 text-right">
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={t("remove.label", { name: assignee.name })}
                        onClick={() => setRemoving(assignee)}
                      >
                        {t("remove.button")}
                      </Button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {moreFailed && <Alert severity="error">{t("moreFailed")}</Alert>}
      <div className="flex flex-wrap gap-2">
        {groups.list.status === "loaded" && groups.list.hasNextPage && (
          <Button
            variant="outline"
            size="sm"
            loading={groups.list.more === "loading"}
            onClick={() => showMore(groups)}
          >
            {t("moreGroups")}
          </Button>
        )}
        {people.list.status === "loaded" && people.list.hasNextPage && (
          <Button
            variant="outline"
            size="sm"
            loading={people.list.more === "loading"}
            onClick={() => showMore(people)}
          >
            {t("morePeople")}
          </Button>
        )}
      </div>
      {removing && (
        <ConfirmDialog
          title={t("remove.title", { name: removing.name })}
          description={
            <>
              {t(removing.username === null ? "remove.group" : "remove.person", {
                name: removing.name,
                where: formatWhere(removing),
              })}
              {removing.userId !== null && removing.userId === user?.id && (
                <strong className="mt-2 block">{t("remove.ownAccess")}</strong>
              )}
              {removing.appliesToOwnRecords && (
                <strong className="mt-2 block">
                  {t("remove.ownRecords", { name: removing.name })}
                </strong>
              )}
            </>
          }
          confirmLabel={t("remove.confirm")}
          pendingLabel={t("remove.pending")}
          cancelLabel={tRoles("cancel")}
          errorMessage={t("remove.failed")}
          onConfirm={() => confirmRemove(removing)}
          onClose={() => setRemoving(null)}
        />
      )}
    </div>
  );
}

/** Where a list loaded a page at a time stands; `more` says how loading the next page went. */
type PagedListState<T> =
  | { status: "loading" | "failed" }
  | { status: "loaded"; entries: T[]; hasNextPage: boolean; more: "idle" | "loading" | "failed" };

/**
 * A list loaded `pageSize` entries at a time: the first page once there is a token, the next on
 * `loadMore`, which resolves to the first entry it added, or null when it added none. `remove`
 * takes one entry off the list. Loads again from the start when `load` changes, so pass a stable
 * function.
 */
function usePagedList<T>(
  token: string | null,
  load: (token: string, page: RoleAssignmentPageQuery) => Promise<T[]>,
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
