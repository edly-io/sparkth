"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { UserPlus } from "lucide-react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { ConfirmDialog } from "@/core/components/ui/ConfirmDialog";
import { Input } from "@/core/components/ui/Input";
import { Select } from "@/core/components/ui/Select";
import { Spinner } from "@/core/components/ui/Spinner";
import { groupRoleAssignmentsByAssignee } from "@/core/permissions/assignees";
import { listRoleAssignments, revokeUserRoleAssignment } from "@/core/permissions/client";
import { ASSIGNMENTS_PAGE_SIZE, MAX_SEARCH_QUERY_LENGTH } from "@/core/permissions/constants";
import { CORE_SCOPES } from "@/core/permissions/permissions";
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

/** The People & access tab: who holds which role, where, and since when. */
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
  const [searchText, setSearchText] = useState("");
  const [search, setSearch] = useState("");
  // What is chosen in the "Where it applies" dropdown, such as "plugin"; empty means Anywhere.
  const [scope, setScope] = useState("");
  const roles = useRoleOptions();
  // The id of the role chosen in the "Role" dropdown, as its option's value; empty means All roles.
  const [roleId, setRoleId] = useState("");
  // How many roles the viewer has revoked here; each one loads the list again.
  const [revokeCount, setRevokeCount] = useState(0);
  const searchBox = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const timer = setTimeout(() => setSearch(searchText.trim()), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [searchText]);

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap">
        <div className="sm:w-96">
          <Input
            ref={searchBox}
            id="assignment-search"
            type="search"
            aria-label={t("search")}
            placeholder={t("search")}
            value={searchText}
            maxLength={MAX_SEARCH_QUERY_LENGTH}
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
              ...CORE_SCOPES.map((option) => ({ value: option, label: t(`scopes.${option}`) })),
            ]}
            className="border py-1.5 pl-3 text-sm"
          />
        </div>
        {canAssign && (
          <Button asChild variant="outline" size="sm" className="py-2 sm:ml-auto">
            <Link href={ASSIGN_ROLE_PATH}>
              <UserPlus className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {tPermissions("assign.title")}
            </Link>
          </Button>
        )}
      </div>
      {/* A new list per search, filter and revoke, so an answer to an earlier one changes nothing. */}
      <AssigneeList
        key={`${roleId}:${scope}:${search}:${revokeCount}`}
        search={search}
        scope={scope}
        roleId={roleId}
        canRevoke={canRevoke}
        onRevoked={() => {
          setRevokeCount((count) => count + 1);
          // The Revoke button that had focus is gone with the old list.
          searchBox.current?.focus();
        }}
      />
    </div>
  );
}

/**
 * The people whose role assignments match `search`, `scope` and `roleId` (an empty one is left
 * out), a page at a time. With `canRevoke`, a role a user granted can be revoked, after asking.
 */
function AssigneeList({
  search,
  scope,
  roleId,
  canRevoke,
  onRevoked,
}: {
  search: string;
  scope: string;
  roleId: string;
  canRevoke: boolean;
  onRevoked: () => void;
}) {
  const t = useTranslations("permissions.people");
  const tRoles = useTranslations("permissions.roles");
  const getScopeLabel = useScopeLabel();
  const { token, user } = useAuth();
  const [total, setTotal] = useState(0);
  const getAssignees = useCallback(
    async (activeToken: string, page: PageRequest) => {
      const response = await listRoleAssignments(activeToken, {
        ...page,
        ...(search && { search }),
        ...(scope && { scope }),
        ...(roleId && { role_id: Number(roleId) }),
      });
      // A page past the end is empty and says the total is 0. Keep the total we already have.
      if (page.offset === 0 || response.assignments.length > 0) setTotal(response.total);
      return groupRoleAssignmentsByAssignee(response.assignments);
    },
    [search, scope, roleId],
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
        return (
          <p className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground">
            {search || scope || roleId ? t("noMatches") : t("empty")}
          </p>
        );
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
              {t("showing", { shown: list.entries.length, total })}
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
