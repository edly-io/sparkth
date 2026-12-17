"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { UserPlus } from "lucide-react";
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
  SCOPE_FILTER_KEY,
  type AssignmentFilters,
} from "@/core/permissions/assignmentFilter";
import { listRoleAssignments, revokeUserRoleAssignment } from "@/core/permissions/client";
import { ASSIGNMENTS_PAGE_SIZE } from "@/core/permissions/constants";
import { PERMISSION_SCOPES } from "@/core/permissions/permissions";
import { SEARCH_DELAY_MS } from "@/core/users/constants";
import { AssigneeRolesTable } from "@/core/permissions/components/ui/AssigneeRolesTable";
import { usePagedList, useScopeLabel, type PageRequest } from "@/core/permissions/hooks";
import { ASSIGN_ROLE_PATH } from "@/core/permissions/paths";
import { ASSIGN_ROLE_CHECKS } from "@/core/permissions/section";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { RoleAssignmentResponse } from "@/core/permissions/types";
import { ApiRequestError } from "@/lib/api";
import { usePermissionChecks } from "@/lib/permissions/hooks";
import { useRoleOptions } from "./hooks";

/**
 * The People & access tab: who holds which role, where, and since when, with a filter bar above.
 * A viewer who may revoke roles can revoke the ones a user granted.
 */
export default function PeoplePage() {
  const t = useTranslations("permissions.people");
  const { token } = useAuth();
  const tPermissions = useTranslations("permissions");
  const [canRevoke, ...assignAllowed] = usePermissionChecks(token, [
    { permission: "role.revoke", scope: "role" },
    ...ASSIGN_ROLE_CHECKS,
  ]).map((access) => access === "allowed");
  // The Assign role page turns away anyone who fails one of these, so the link is not offered to them.
  const canAssign = assignAllowed.every(Boolean);
  const [query, setQuery] = useState("");
  // The query the list shows: the typed one, once the viewer has stopped typing.
  const [appliedQuery, setAppliedQuery] = useState("");
  const { roles, failed: rolesFailed } = useRoleOptions();
  // How many roles the viewer has revoked here; each one loads the list again.
  const [revokeCount, setRevokeCount] = useState(0);
  // How many people the list on show found, once it has loaded.
  const [total, setTotal] = useState<number>();
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const timer = setTimeout(() => setAppliedQuery(query), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [query]);

  const filters = getAssignmentFilters(appliedQuery, roles);
  const listKey = `${filters.roleIds}:${filters.scopes}:${filters.search}:${revokeCount}`;
  const matchCount = filters.hasNoMatches ? 0 : total;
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
      key: SCOPE_FILTER_KEY,
      description: t("filter.where"),
      values: PERMISSION_SCOPES.map((scope) => ({
        value: scope,
        description: t(`scopes.${scope}`),
      })),
    },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
        <div className="min-w-0 flex-1">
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
          />
        </div>
        {canAssign && (
          <Button asChild variant="outline" size="sm" className="py-2">
            <Link href={ASSIGN_ROLE_PATH}>
              <UserPlus className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {tPermissions("assign.title")}
            </Link>
          </Button>
        )}
      </div>
      <p role="status" className="sr-only">
        {appliedQuery.trim() && matchCount !== undefined
          ? t("filter.matches", { count: matchCount })
          : ""}
      </p>
      {rolesFailed && <Alert severity="error">{t("filter.rolesFailed")}</Alert>}
      {filters.hasNoMatches && <NoAssignees message={t("noMatches")} />}
      {!filters.hasNoMatches && (
        <div ref={listRef} tabIndex={-1}>
          <AssigneeList
            key={listKey}
            initialFilters={filters}
            onTotalChange={setTotal}
            canRevoke={canRevoke}
            onRevoked={() => {
              setRevokeCount((count) => count + 1);
              listRef.current?.focus();
            }}
          />
        </div>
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
 * it starts with, so a change of filters needs a new list.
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
  const tForm = useTranslations("permissions.form");
  const tList = useTranslations("permissions.list");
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
          {list.more === "failed" && <Alert severity="error">{tList("moreFailed")}</Alert>}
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
                {tList("more")}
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
              cancelLabel={tForm("cancel")}
              errorMessage={t("revoke.failed")}
              onConfirm={() => confirmRevoke(revoking)}
              onClose={() => setRevoking(null)}
            />
          )}
        </div>
      );
  }
}
