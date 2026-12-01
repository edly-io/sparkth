"use client";

import { useTranslations } from "next-intl";
import { Alert } from "@/core/components/ui/Alert";
import { Spinner } from "@/core/components/ui/Spinner";
import { RoleAssignmentTable } from "@/core/permissions/components/ui/RoleAssignmentTable";
import { useRoleAssignmentPage } from "./hooks";

/** The People & access tab: who holds which role, where, and since when. */
export default function PeoplePage() {
  const t = useTranslations("permissions.people");
  const page = useRoleAssignmentPage();

  switch (page.status) {
    case "loading":
      return (
        <div role="status" aria-label={t("loading")} className="flex justify-center py-24">
          <Spinner />
        </div>
      );
    case "failed":
      return <Alert severity="error">{t("loadFailed")}</Alert>;
    case "loaded":
      if (page.assignments.length === 0) {
        return (
          <div className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground">
            {t("empty")}
          </div>
        );
      }
      return <RoleAssignmentTable assignments={page.assignments} />;
  }
}
