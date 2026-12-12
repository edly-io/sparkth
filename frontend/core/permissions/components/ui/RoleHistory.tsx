"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { fetchAuditHistory } from "@/core/audit/client";
import type { AuditHistoryEntry } from "@/core/audit/types";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { Spinner } from "@/core/components/ui/Spinner";
import { RoleHistoryEntry } from "@/core/permissions/components/ui/RoleHistoryEntry";
import type { PermissionResponse } from "@/core/permissions/types";

type HistoryState =
  | { status: "loading" }
  | { status: "failed" }
  | {
      status: "loaded";
      entries: AuditHistoryEntry[];
      nextBeforeId: number | null;
      more: "idle" | "loading" | "failed";
    };

/**
 * A timeline of the changes to the role `roleId`, most recently recorded first, a page at a time.
 * Each permission in it is named by its label in `permissions`.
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
  const rows = useRef(new Map<number, HTMLLIElement>());
  // The first entry a Show more added, focused once it is shown.
  const [focusId, setFocusId] = useState<number | null>(null);

  useEffect(() => {
    if (focusId === null) return;
    rows.current.get(focusId)?.focus();
    setFocusId(null);
  }, [focusId]);

  useEffect(() => {
    setHistory({ status: "loading" });
    if (!token) return;
    let active = true;
    fetchAuditHistory(token, "role", String(roleId))
      .then((page) => {
        if (!active) return;
        setHistory({
          status: "loaded",
          entries: page.items,
          nextBeforeId: page.next_before_id,
          more: "idle",
        });
      })
      .catch((error: unknown) => {
        console.error("Loading the role's history failed:", error);
        if (active) setHistory({ status: "failed" });
      });
    return () => {
      active = false;
    };
  }, [token, roleId]);

  const showMore = async () => {
    if (history.status !== "loaded" || history.nextBeforeId === null || !token) return;
    const loading: HistoryState = { ...history, more: "loading" };
    setHistory(loading);
    // Applies the outcome only while the list is still the one shown, so a page arriving after
    // another role was opened changes nothing.
    const finish = (next: HistoryState) =>
      setHistory((current) => (current === loading ? next : current));
    try {
      const page = await fetchAuditHistory(token, "role", String(roleId), history.nextBeforeId);
      finish({
        status: "loaded",
        entries: [...history.entries, ...page.items],
        nextBeforeId: page.next_before_id,
        more: "idle",
      });
      if (page.items.length > 0) setFocusId(page.items[0].id);
    } catch (error) {
      console.error("Loading more of the role's history failed:", error);
      finish({ ...history, more: "failed" });
    }
  };

  if (history.status === "loading") {
    return (
      <div role="status" aria-label={t("loading")} className="flex justify-center py-8">
        <Spinner size="md" />
      </div>
    );
  }
  if (history.status === "failed") return <Alert severity="error">{t("failed")}</Alert>;
  if (history.entries.length === 0) {
    return (
      <p className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground">
        {t("empty")}
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <ol aria-label={t("label")}>
        {history.entries.map((entry) => (
          <RoleHistoryEntry
            key={entry.id}
            ref={(row) => {
              if (row) rows.current.set(entry.id, row);
              else rows.current.delete(entry.id);
            }}
            entry={entry}
            permissions={permissions}
          />
        ))}
      </ol>
      {history.more === "failed" && <Alert severity="error">{t("moreFailed")}</Alert>}
      {history.nextBeforeId !== null && (
        <Button
          variant="outline"
          size="sm"
          className="self-start"
          loading={history.more === "loading"}
          onClick={showMore}
        >
          {t("more")}
        </Button>
      )}
    </div>
  );
}
