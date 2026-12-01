"use client";

import { useCallback, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { Spinner } from "@/core/components/ui/Spinner";
import { listRoleAssignments } from "@/core/permissions/client";
import { ASSIGNMENTS_PAGE_SIZE } from "@/core/permissions/constants";
import { RoleAssignmentTable } from "@/core/permissions/components/ui/RoleAssignmentTable";
import { usePagedList, type PageRequest } from "@/core/permissions/hooks";
import type { RoleAssignmentResponse } from "@/core/permissions/types";

/** The People & access tab: who holds which role, where, and since when. */
export default function PeoplePage() {
  const t = useTranslations("permissions.people");
  const { token } = useAuth();
  const [total, setTotal] = useState(0);
  const getRoleAssignments = useCallback(async (activeToken: string, page: PageRequest) => {
    const response = await listRoleAssignments(activeToken, page);
    // Asking for rows after the last one returns no rows and a total of zero, so that total is ignored.
    if (page.offset === 0 || response.assignments.length > 0) setTotal(response.total);
    return response.assignments;
  }, []);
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
            {t("empty")}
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
