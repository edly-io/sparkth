"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { ConfirmDialog } from "@/core/components/ui/ConfirmDialog";
import { QueryFilterBar } from "@/core/components/ui/QueryFilterBar/QueryFilterBar";
import type { QueryQualifier } from "@/core/components/ui/QueryFilterBar/queryFilter";
import { Spinner } from "@/core/components/ui/Spinner";
import { groupRoleAssignmentsByAssignee } from "@/core/permissions/assignees";
import {
  getAssignmentFilters,
  getRoleFilterValue,
  ROLE_FILTER_KEY,
  WHERE_FILTER_KEY,
  type AssignmentFilters,
} from "@/core/permissions/assignmentFilter";
import { listRoleAssignments, revokeUserRoleAssignment } from "@/core/permissions/client";
import {
  ASSIGNMENT_SEARCH_DELAY_MS,
  ASSIGNMENTS_PAGE_SIZE,
  SCOPES,
} from "@/core/permissions/constants";
import { AssigneeRolesTable } from "@/core/permissions/components/ui/AssigneeRolesTable";
import { usePagedList, useScopeLabel, type PageRequest } from "@/core/permissions/hooks";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { RoleAssignmentResponse } from "@/core/permissions/types";
import { ApiRequestError } from "@/lib/api";
import { usePermissionCheck } from "@/lib/permissions/hooks";
import { useRoleOptions } from "./hooks";

/**
 * The People & access tab: who holds which role, where, and since when. A filter bar narrows it by
 * name and by `role:` and `where:`, and a screen reader hears how many people match. It says so when
 * the roles to filter by could not be loaded. A viewer who may revoke roles can revoke the ones a
 * user granted.
 */
export default function PeoplePage() {
  const t = useTranslations("permissions.people");
  const { token } = useAuth();
  const canRevoke = usePermissionCheck(token, "role.revoke", { scope: "role" }) === "allowed";
  const [query, setQuery] = useState("");
  // The query the list shows: the typed one, once the viewer has stopped typing.
  const [appliedQuery, setAppliedQuery] = useState("");
  const { roles, failed: rolesFailed } = useRoleOptions();
  // How many roles the viewer has revoked here; each one loads the list again.
  const [revokeCount, setRevokeCount] = useState(0);
  // How many people the list on show found, once it has loaded.
  const [total, setTotal] = useState<number>();
  const filterBar = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const timer = setTimeout(() => setAppliedQuery(query), ASSIGNMENT_SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [query]);

  const filters = getAssignmentFilters(appliedQuery, roles);
  const listKey = `${filters.roleIds}:${filters.scopes}:${filters.search}:${revokeCount}`;
  // Without the roles, a role's name cannot be turned into the role to ask for.
  const roleFilterFailed = rolesFailed && filters.filtersByRole;
  let matchCount = total;
  if (filters.matchesNobody) matchCount = roleFilterFailed ? undefined : 0;
  const qualifiers: QueryQualifier[] = [
    {
      key: ROLE_FILTER_KEY,
      description: t("filter.role"),
      values: roles.map((role) => ({
        value: getRoleFilterValue(role.name),
        description: formatRoleName(role.name),
      })),
    },
    {
      key: WHERE_FILTER_KEY,
      description: t("filter.where"),
      values: SCOPES.map((scope) => ({ value: scope, description: t(`scopes.${scope}`) })),
    },
  ];

  return (
    <div className="space-y-4">
      <QueryFilterBar
        value={query}
        onChange={setQuery}
        qualifiers={qualifiers}
        label={t("filter.label")}
        placeholder={t("filter.placeholder")}
        clearLabel={t("filter.clear")}
        suggestionsLabel={t("filter.suggestions")}
        // The count is for the applied query, so it waits while the typed one is ahead of it.
        resultCount={query === appliedQuery ? matchCount : undefined}
        inputRef={filterBar}
      />
      <p role="status" className="sr-only">
        {appliedQuery.trim() && matchCount !== undefined
          ? t("filter.matches", { count: matchCount })
          : ""}
      </p>
      {roleFilterFailed && <Alert severity="error">{t("filter.rolesFailed")}</Alert>}
      {filters.matchesNobody && !roleFilterFailed && <NoAssignees message={t("noMatches")} />}
      {!filters.matchesNobody && (
        // A new list per filter and revoke, so an answer to an earlier one changes nothing.
        <AssigneeList
          key={listKey}
          initialFilters={filters}
          onTotalChange={setTotal}
          canRevoke={canRevoke}
          onRevoked={() => {
            setRevokeCount((count) => count + 1);
            // The Revoke button that had focus is gone with the old list.
            filterBar.current?.focus();
          }}
        />
      )}
    </div>
  );
}

/** What the tab shows in place of the table when it lists no one. */
function NoAssignees({ message }: { message: string }) {
  return (
    <p className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground">
      {message}
    </p>
  );
}

/**
 * The people whose role assignments match `initialFilters`, a page at a time. It keeps the filters
 * it starts with, so a change of filters needs a new list. `onTotalChange` gets how many people
 * match, or undefined while that is not known. With `canRevoke`, a role a user granted can be
 * revoked, after asking.
 */
function AssigneeList({
  initialFilters,
  onTotalChange,
  canRevoke,
  onRevoked,
}: {
  initialFilters: AssignmentFilters;
  onTotalChange: (total: number | undefined) => void;
  canRevoke: boolean;
  onRevoked: () => void;
}) {
  const t = useTranslations("permissions.people");
  const tRoles = useTranslations("permissions.roles");
  const getScopeLabel = useScopeLabel();
  const { token, user } = useAuth();
  const [{ search, roleIds, scopes }] = useState(initialFilters);
  const [total, setTotal] = useState<number>();
  useEffect(() => onTotalChange(total), [total, onTotalChange]);
  const getAssignees = useCallback(
    async (activeToken: string, page: PageRequest) => {
      const response = await listRoleAssignments(activeToken, {
        ...page,
        ...(search && { search }),
        ...(scopes.length > 0 && { scope: scopes }),
        ...(roleIds.length > 0 && { role_id: roleIds }),
      });
      // A page past the end is empty and says the total is 0. Keep the total we already have.
      if (page.offset === 0 || response.assignments.length > 0) setTotal(response.total);
      return groupRoleAssignmentsByAssignee(response.assignments);
    },
    [search, scopes, roleIds],
  );
  const { list, loadMore } = usePagedList(token, getAssignees, ASSIGNMENTS_PAGE_SIZE);
  // The first person "Show more" added; the table moves focus to them.
  const [focusedAssigneeId, setFocusedAssigneeId] = useState<number>();
  // The assignment the viewer is being asked about revoking.
  const [revoking, setRevoking] = useState<RoleAssignmentResponse | null>(null);

  const confirmRevoke = async (assignment: RoleAssignmentResponse) => {
    if (!token) throw new Error("not signed in");
    try {
      await revokeUserRoleAssignment(token, assignment.role_id, assignment.id);
    } catch (error) {
      // Someone else already revoked it: the list loads again all the same.
      if (!(error instanceof ApiRequestError && error.status === 404)) throw error;
    }
    onRevoked();
  };

  switch (list.status) {
    case "loading":
      return (
        <div role="status" aria-label={t("loading")} className="flex justify-center py-24">
          <Spinner />
        </div>
      );
    case "failed":
      return <Alert severity="error">{t("loadFailed")}</Alert>;
    case "loaded":
      if (list.entries.length === 0) {
        const filtered = search !== "" || scopes.length > 0 || roleIds.length > 0;
        return <NoAssignees message={filtered ? t("noMatches") : t("empty")} />;
      }
      return (
        <div className="space-y-4">
          <AssigneeRolesTable
            assignees={list.entries}
            focusedAssigneeId={focusedAssigneeId}
            onRevoke={canRevoke ? setRevoking : undefined}
          />
          {list.more === "failed" && <Alert severity="error">{t("moreFailed")}</Alert>}
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm text-muted-foreground">
              {t("showing", { shown: list.entries.length, total: total ?? 0 })}
            </p>
            {list.hasNextPage && (
              <Button
                variant="outline"
                size="sm"
                loading={list.more === "loading"}
                onClick={async () => setFocusedAssigneeId((await loadMore())?.id)}
              >
                {t("more")}
              </Button>
            )}
          </div>
          {revoking && (
            <ConfirmDialog
              title={t("revoke.title", {
                role: formatRoleName(revoking.role_name),
                name: revoking.assignee_name,
              })}
              description={
                <>
                  {t("revoke.description", {
                    name: revoking.assignee_name,
                    where:
                      revoking.scope_object_id === null
                        ? getScopeLabel(revoking.scope)
                        : `${getScopeLabel(revoking.scope)} · ${revoking.scope_object_id}`,
                  })}
                  {revoking.assignee_id === user?.id && (
                    <strong className="mt-2 block">{t("revoke.ownAccess")}</strong>
                  )}
                </>
              }
              confirmLabel={t("revoke.button")}
              pendingLabel={t("revoke.pending")}
              cancelLabel={tRoles("cancel")}
              errorMessage={t("revoke.failed")}
              onConfirm={() => confirmRevoke(revoking)}
              onClose={() => setRevoking(null)}
            />
          )}
        </div>
      );
  }
}
