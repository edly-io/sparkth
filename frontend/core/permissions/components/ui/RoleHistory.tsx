"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { fetchAuditHistory } from "@/core/audit/client";
import type { AuditHistoryEvent } from "@/core/audit/types";
import { Alert } from "@/core/components/ui/Alert";
import { Spinner } from "@/core/components/ui/Spinner";
import { RoleHistoryEvent } from "@/core/permissions/components/ui/RoleHistoryEvent";
import type { PermissionResponse } from "@/core/permissions/types";

type HistoryState =
  | { status: "loading" }
  | { status: "failed" }
  | { status: "loaded"; events: AuditHistoryEvent[] };

/**
 * A timeline of the most recent changes to the role `roleId`, most recently recorded first. Each
 * permission in it is named by its label in `permissions`.
 */
export function RoleHistory({
  roleId,
  permissions,
}: {
  roleId: number;
  permissions: PermissionResponse[];
}) {
  const t = useTranslations("permissions.roles.detail.history");
  const { token } = useAuth();
  const [history, setHistory] = useState<HistoryState>({ status: "loading" });

  useEffect(() => {
    setHistory({ status: "loading" });
    if (!token) return;
    let active = true;
    fetchAuditHistory(token, "role", String(roleId))
      .then((page) => {
        if (active) setHistory({ status: "loaded", events: page.items });
      })
      .catch((error: unknown) => {
        console.error("Loading the role's history failed:", error);
        if (active) setHistory({ status: "failed" });
      });
    return () => {
      active = false;
    };
  }, [token, roleId]);

  if (history.status === "loading") {
    return (
      <div role="status" aria-label={t("loading")} className="flex justify-center py-8">
        <Spinner size="md" />
      </div>
    );
  }
  if (history.status === "failed") return <Alert severity="error">{t("failed")}</Alert>;
  if (history.events.length === 0) {
    return (
      <p className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground">
        {t("empty")}
      </p>
    );
  }

  return (
    <ol role="list" aria-label={t("label")}>
      {history.events.map((event) => (
        <RoleHistoryEvent key={event.id} event={event} permissions={permissions} />
      ))}
    </ol>
  );
}
