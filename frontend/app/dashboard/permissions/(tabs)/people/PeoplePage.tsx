"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { ConfirmDialog } from "@/core/components/ui/ConfirmDialog";
import { Input } from "@/core/components/ui/Input";
import { Select } from "@/core/components/ui/Select";
import { Spinner } from "@/core/components/ui/Spinner";
import {
  listRoleAssignments,
  revokeGroupRoleAssignment,
  revokeUserRoleAssignment,
} from "@/core/permissions/client";
import {
  ASSIGNMENT_SEARCH_DELAY_MS,
  ASSIGNMENTS_PAGE_SIZE,
  MAX_ASSIGNMENT_SEARCH_LENGTH,
  SCOPES,
} from "@/core/permissions/constants";
import { RoleAssignmentTable } from "@/core/permissions/components/ui/RoleAssignmentTable";
import { usePagedList, useScopeLabel, type PageRequest } from "@/core/permissions/hooks";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { RoleAssignmentResponse } from "@/core/permissions/types";
import { ApiRequestError } from "@/lib/api";
import { usePermissionCheck } from "@/lib/permissions/hooks";
import { useRoleOptions } from "./hooks";

/**
 * The People & access tab: who holds which role, where, and since when. It can be searched and
 * filtered, and a viewer who may revoke roles can revoke the ones given directly.
 */
export default function PeoplePage() {
  const t = useTranslations("permissions.people");
  const { token } = useAuth();
  const canRevoke = usePermissionCheck(token, "role.revoke", { scope: "role" }) === "allowed";
  const [searchText, setSearchText] = useState("");
  const [search, setSearch] = useState("");
  // What is chosen in the "Where it applies" dropdown, such as "plugin"; empty means Anywhere.
  const [scope, setScope] = useState("");
  const roles = useRoleOptions();
  // The id of the role chosen in the "Role" dropdown, as its option's value; empty means All roles.
  const [roleId, setRoleId] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => setSearch(searchText.trim()), ASSIGNMENT_SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [searchText]);

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap">
        <div className="sm:w-96">
          <Input
            id="assignment-search"
            type="search"
            aria-label={t("search")}
            placeholder={t("search")}
            value={searchText}
            maxLength={MAX_ASSIGNMENT_SEARCH_LENGTH}
            onChange={(event) => setSearchText(event.target.value)}
            className="border px-3 py-1.5 text-sm"
          />
        </div>
        <div className="sm:w-56">
          <Select
            aria-label={t("role")}
            value={roleId}
            onChange={(event) => setRoleId(event.target.value)}
            options={[
              { value: "", label: t("allRoles") },
              ...roles.map((role) => ({
                value: String(role.id),
                label: formatRoleName(role.name),
              })),
            ]}
            className="border py-1.5 pl-3 text-sm"
          />
        </div>
        <div className="sm:w-56">
          <Select
            aria-label={t("where")}
            value={scope}
            onChange={(event) => setScope(event.target.value)}
            options={[
              { value: "", label: t("anywhere") },
              ...SCOPES.map((option) => ({ value: option, label: t(`scopes.${option}`) })),
            ]}
            className="border py-1.5 pl-3 text-sm"
          />
        </div>
      </div>
      {/* A new list per search and filter, so an answer to an earlier one changes nothing. */}
      <RoleAssignmentList
        key={`${roleId}:${scope}:${search}`}
        search={search}
        scope={scope}
        roleId={roleId}
        canRevoke={canRevoke}
      />
    </div>
  );
}

/**
 * The role assignments matching `search`, `scope` and `roleId` (an empty one is left out), a page
 * at a time. With `canRevoke`, a role given directly can be revoked, after asking.
 */
function RoleAssignmentList({
  search,
  scope,
  roleId,
  canRevoke,
}: {
  search: string;
  scope: string;
  roleId: string;
  canRevoke: boolean;
}) {
  const t = useTranslations("permissions.people");
  const tRoles = useTranslations("permissions.roles");
  const getScopeLabel = useScopeLabel();
  const { token, user } = useAuth();
  const [total, setTotal] = useState(0);
  const getRoleAssignments = useCallback(
    async (activeToken: string, page: PageRequest) => {
      const response = await listRoleAssignments(activeToken, {
        ...page,
        ...(search && { search }),
        ...(scope && { scope }),
        ...(roleId && { role_id: Number(roleId) }),
      });
      // Asking for rows after the last one returns no rows and a total of zero, so that total is ignored.
      if (page.offset === 0 || response.assignments.length > 0) setTotal(response.total);
      return response.assignments;
    },
    [search, scope, roleId],
  );
  const { list, loadMore, remove } = usePagedList(token, getRoleAssignments, ASSIGNMENTS_PAGE_SIZE);
  // The first row "Show more" added; the table moves focus to it.
  const [rowToFocus, setRowToFocus] = useState<RoleAssignmentResponse | null>(null);
  // The assignment the viewer is being asked about revoking.
  const [revoking, setRevoking] = useState<RoleAssignmentResponse | null>(null);

  // Whether the viewer revoked a role, so that a list left empty takes focus.
  const hasRevoked = useRef(false);

  const confirmRevoke = async (
    assignment: RoleAssignmentResponse,
    neighbour: RoleAssignmentResponse | null,
  ) => {
    if (!token) throw new Error("not signed in");
    const revoke =
      assignment.assignee_type === "group" ? revokeGroupRoleAssignment : revokeUserRoleAssignment;
    try {
      await revoke(token, assignment.role_id, assignment.id);
    } catch (error) {
      // Someone else already revoked it: the row goes all the same.
      if (!(error instanceof ApiRequestError && error.status === 404)) throw error;
    }
    hasRevoked.current = true;
    remove(assignment);
    setTotal((current) => current - 1);
    setRevoking(null);
    setRowToFocus(neighbour);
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
      if (list.entries.length === 0 && !list.hasNextPage) {
        return (
          <p
            ref={(message) => {
              if (hasRevoked.current) message?.focus();
            }}
            tabIndex={-1}
            className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground"
          >
            {search || scope || roleId ? t("noMatches") : t("empty")}
          </p>
        );
      }
      return (
        <div className="space-y-4">
          <RoleAssignmentTable
            rows={list.entries}
            focusedRow={rowToFocus}
            onRevoke={
              canRevoke
                ? (row) => {
                    // Cleared so that naming the same row again after this revoke moves focus to it.
                    setRowToFocus(null);
                    setRevoking(row);
                  }
                : undefined
            }
          />
          {list.more === "failed" && <Alert severity="error">{t("moreFailed")}</Alert>}
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm text-muted-foreground">
              {t("showing", { shown: list.entries.length, total })}
            </p>
            {list.hasNextPage && (
              <Button
                variant="outline"
                size="sm"
                loading={list.more === "loading"}
                onClick={async () => setRowToFocus(await loadMore())}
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
                  {t(revoking.assignee_type === "group" ? "revoke.group" : "revoke.person", {
                    name: revoking.assignee_name,
                    where:
                      revoking.scope_object_id === null
                        ? getScopeLabel(revoking.scope)
                        : `${getScopeLabel(revoking.scope)} · ${revoking.scope_object_id}`,
                  })}
                  {revoking.assignee_type === "user" && revoking.assignee_id === user?.id && (
                    <strong className="mt-2 block">{t("revoke.ownAccess")}</strong>
                  )}
                </>
              }
              confirmLabel={t("revoke.confirm")}
              pendingLabel={t("revoke.pending")}
              cancelLabel={tRoles("cancel")}
              errorMessage={t("revoke.failed")}
              onConfirm={() => {
                const index = list.entries.indexOf(revoking);
                return confirmRevoke(
                  revoking,
                  list.entries[index + 1] ?? list.entries[index - 1] ?? null,
                );
              }}
              onClose={() => setRevoking(null)}
            />
          )}
        </div>
      );
  }
}
