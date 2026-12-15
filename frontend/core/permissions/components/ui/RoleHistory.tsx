"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { fetchAuditHistory } from "@/core/audit/client";
import type { AuditHistoryEvent, AuditHistoryPeriod } from "@/core/audit/types";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { QueryFilterBar } from "@/core/components/ui/QueryFilterBar/QueryFilterBar";
import { Spinner } from "@/core/components/ui/Spinner";
import { RoleHistoryEvent } from "@/core/permissions/components/ui/RoleHistoryEvent";
import {
  FROM_FILTER_KEY,
  getHistoryFilters,
  TO_FILTER_KEY,
} from "@/core/permissions/historyFilter";
import { usePagedList, type PageRequest } from "@/core/permissions/hooks";
import type { PermissionResponse } from "@/core/permissions/types";
import { SEARCH_DELAY_MS } from "@/core/users/constants";

/** How many events a role's history shows before "show more". */
export const HISTORY_PAGE_SIZE = 50;

/**
 * The changes to the role `roleId`, with a filter bar above that narrows them to a period with
 * `from:` and `to:` dates. Each permission is named by its label in `permissions`.
 */
export function RoleHistory({
  roleId,
  permissions,
}: {
  roleId: number;
  permissions: PermissionResponse[];
}) {
  const t = useTranslations("permissions.roles.detail.history");
  const [query, setQuery] = useState("");
  // The query the timeline shows: the last typed one whose dates could be read, once the viewer has
  // stopped typing. A date still being typed leaves the timeline as it is.
  const [appliedQuery, setAppliedQuery] = useState("");
  const [isInvalid, setIsInvalid] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => {
      const typed = getHistoryFilters(query);
      setIsInvalid(typed.isInvalid);
      if (!typed.isInvalid) setAppliedQuery(query);
    }, SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [query]);

  const { period } = getHistoryFilters(appliedQuery);

  return (
    <div className="space-y-4">
      <QueryFilterBar
        value={query}
        onChange={setQuery}
        qualifiers={[
          { key: FROM_FILTER_KEY, description: t("filter.from"), values: [] },
          { key: TO_FILTER_KEY, description: t("filter.to"), values: [] },
        ]}
        label={t("filter.label")}
        placeholder={t("filter.placeholder")}
        clearLabel={t("filter.clear")}
        suggestionsLabel={t("filter.suggestions")}
      />
      {isInvalid && (
        <Alert role="status" severity="warning">
          {t("filter.invalid")}
        </Alert>
      )}
      <RoleHistoryTimeline roleId={roleId} period={period} permissions={permissions} />
    </div>
  );
}

/**
 * A timeline of the changes to the role `roleId` within `period`, most recently recorded first, a
 * page at a time.
 */
function RoleHistoryTimeline({
  roleId,
  period: { from, to },
  permissions,
}: {
  roleId: number;
  period: AuditHistoryPeriod;
  permissions: PermissionResponse[];
}) {
  const t = useTranslations("permissions.roles.detail.history");
  const { token } = useAuth();
  // The next page is the events recorded before the last one shown.
  const loadEvents = useCallback(
    async (activeToken: string, { limit }: PageRequest, shown: AuditHistoryEvent[]) =>
      (
        await fetchAuditHistory(
          activeToken,
          "role",
          String(roleId),
          { from, to },
          limit,
          shown.at(-1)?.id,
        )
      ).items,
    [roleId, from, to],
  );
  const { list: history, loadMore } = usePagedList(token, loadEvents, HISTORY_PAGE_SIZE);
  const rows = useRef(new Map<number, HTMLLIElement>());
  // The first event a Show more added, focused once it is shown.
  const [focusId, setFocusId] = useState<number | null>(null);

  useEffect(() => {
    if (focusId === null) return;
    rows.current.get(focusId)?.focus();
    setFocusId(null);
  }, [focusId]);

  const showMore = async () => {
    const firstAdded = await loadMore();
    if (firstAdded) setFocusId(firstAdded.id);
  };

  if (history.status === "loading") {
    return (
      <div role="status" aria-label={t("loading")} className="flex justify-center py-8">
        <Spinner size="md" />
      </div>
    );
  }
  if (history.status !== "loaded") return <Alert severity="error">{t("failed")}</Alert>;
  if (history.entries.length === 0) {
    return (
      <p
        role="status"
        className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground"
      >
        {t(from || to ? "filter.noMatches" : "empty")}
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <ol role="list" aria-label={t("label")}>
        {history.entries.map((event) => (
          <RoleHistoryEvent
            key={event.id}
            ref={(row) => {
              if (row) rows.current.set(event.id, row);
              else rows.current.delete(event.id);
            }}
            event={event}
            permissions={permissions}
          />
        ))}
      </ol>
      {history.more === "failed" && <Alert severity="error">{t("moreFailed")}</Alert>}
      {history.hasNextPage && (
        <Button
          variant="outline"
          size="sm"
          className="self-start"
          loading={history.more === "loading"}
          spinnerLabel={t("loadingMore")}
          onClick={showMore}
        >
          {t("more")}
        </Button>
      )}
    </div>
  );
}
