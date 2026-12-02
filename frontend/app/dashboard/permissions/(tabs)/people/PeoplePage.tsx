"use client";

import { useCallback, useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { Input } from "@/core/components/ui/Input";
import { Select } from "@/core/components/ui/Select";
import { Spinner } from "@/core/components/ui/Spinner";
import { listRoleAssignments } from "@/core/permissions/client";
import {
  ASSIGNMENT_SEARCH_DELAY_MS,
  ASSIGNMENTS_PAGE_SIZE,
  MAX_ASSIGNMENT_SEARCH_LENGTH,
  SCOPES,
} from "@/core/permissions/constants";
import { RoleAssignmentTable } from "@/core/permissions/components/ui/RoleAssignmentTable";
import { usePagedList, type PageRequest } from "@/core/permissions/hooks";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { RoleAssignmentResponse } from "@/core/permissions/types";
import { useRoleOptions } from "./hooks";

/**
 * The People & access tab: who holds which role, where, and since when, with a search by name and
 * filters by role and by kind of place.
 */
export default function PeoplePage() {
  const t = useTranslations("permissions.people");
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
      />
    </div>
  );
}

/**
 * The assignments of the role `roleId` at `scope` of the assignees whose name contains `search`,
 * shown a page at a time. An empty `search`, `scope` or `roleId` leaves that filter out.
 */
function RoleAssignmentList({
  search,
  scope,
  roleId,
}: {
  search: string;
  scope: string;
  roleId: string;
}) {
  const t = useTranslations("permissions.people");
  const { token } = useAuth();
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
  const { list, loadMore } = usePagedList(token, getRoleAssignments, ASSIGNMENTS_PAGE_SIZE);
  // The first row "Show more" added; the table moves focus to it.
  const [rowToFocus, setRowToFocus] = useState<RoleAssignmentResponse | null>(null);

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
          <div className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground">
            {search || scope || roleId ? t("noMatches") : t("empty")}
          </div>
        );
      }
      return (
        <div className="space-y-4">
          <RoleAssignmentTable rows={list.entries} focusedRow={rowToFocus} />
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
        </div>
      );
  }
}
