"use client";

import { useCallback, useEffect, useRef, useState, type ReactNode, type Ref } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { fetchAuditHistory } from "@/core/audit/client";
import type { AuditHistoryEvent, AuditHistoryPeriod } from "@/core/audit/types";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { QueryFilterBar } from "@/core/components/ui/QueryFilterBar/QueryFilterBar";
import { Spinner } from "@/core/components/ui/Spinner";
import {
  FROM_FILTER_KEY,
  getHistoryFilters,
  TO_FILTER_KEY,
} from "@/core/permissions/historyFilter";
import { usePagedList, type PageRequest } from "@/core/permissions/hooks";
import { SEARCH_DELAY_MS } from "@/lib/search/constants";
import { useDebouncedValue } from "@/lib/search/hooks";

/** How many events a history shows before "show more". */
export const HISTORY_PAGE_SIZE = 50;

/** How an update to a name and description reads, and the names it fills in. */
export type UpdateMessage = {
  key: "updated" | "renamed" | "described" | "renamedAndDescribed";
  values?: { from: string; to: string };
};

/** How an update to a name or description reads: what changed, or just that it was updated. */
export function getUpdateMessage(event: AuditHistoryEvent): UpdateMessage {
  const { old_values: before, new_values: after } = event;
  if (!before || !after) return { key: "updated" };
  const from = before.name;
  const to = after.name;
  const names =
    typeof from === "string" && typeof to === "string" && from !== to ? { from, to } : null;
  const described = before.description !== after.description;
  if (names) return { key: described ? "renamedAndDescribed" : "renamed", values: names };
  return { key: described ? "described" : "updated" };
}

/** Who did `event`: their name, the person's id when they have none, or else the kind of actor. */
export function getActorName(
  event: AuditHistoryEvent,
  t: ReturnType<typeof useTranslations<"permissions.history">>,
): string {
  return (
    event.actor_label ??
    (event.actor_type === "user" && event.actor_id
      ? t("unknownPerson", { id: event.actor_id })
      : (event.actor_id ?? event.actor_type))
  );
}

/** One event on a history timeline: what happened, as `children` say it, then when. */
export function HistoryEvent({
  ref,
  event,
  children,
}: {
  ref?: Ref<HTMLLIElement>;
  event: AuditHistoryEvent;
  children: ReactNode;
}) {
  const format = useFormatter();

  return (
    <li ref={ref} tabIndex={-1} className="group/event relative pb-5 pl-6 last:pb-0">
      <span
        aria-hidden="true"
        className="absolute -bottom-[5px] left-1 top-[15px] w-0.5 bg-border group-last/event:hidden"
      />
      <span
        aria-hidden="true"
        className="absolute left-0 top-[5px] h-2.5 w-2.5 rounded-full bg-primary-500"
      />
      <p className="text-sm text-foreground">{children}</p>
      <time dateTime={event.occurred_at} className="mt-0.5 block text-xs text-muted-foreground">
        {format.dateTime(new Date(event.occurred_at), { dateStyle: "medium", timeStyle: "short" })}
      </time>
    </li>
  );
}

/** What a history shows: the object it is of, and how its list and each event read. */
interface HistoryProps {
  /** The kind of object, such as `role` or `group`, and its id. */
  targetType: string;
  targetId: string;
  /** The list's accessible name. */
  label: string;
  /** What to say when nothing has been recorded. */
  empty: string;
  /** One event on the timeline, as a list item that takes `ref`. */
  renderEvent: (event: AuditHistoryEvent, ref: Ref<HTMLLIElement>) => ReactNode;
}

/**
 * The changes to one object, with a filter bar above that narrows them to a period with `from:`
 * and `to:` dates.
 */
export function History({ targetType, targetId, label, empty, renderEvent }: HistoryProps) {
  const t = useTranslations("permissions.history");
  const [query, setQuery] = useState("");
  const { period: typedPeriod, isInvalid } = getHistoryFilters(
    useDebouncedValue(query, SEARCH_DELAY_MS),
  );
  const { from, to } = typedPeriod;
  // The period the timeline shows: the last one typed whose dates could be read. A date that
  // cannot be read leaves the timeline as it is.
  const [period, setPeriod] = useState<AuditHistoryPeriod>({});

  useEffect(() => {
    if (!isInvalid) setPeriod({ from, to });
  }, [isInvalid, from, to]);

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
      <HistoryTimeline
        targetType={targetType}
        targetId={targetId}
        label={label}
        empty={empty}
        renderEvent={renderEvent}
        period={period}
      />
    </div>
  );
}

/** The object's changes within `period`, most recently recorded first, a page at a time. */
function HistoryTimeline({
  targetType,
  targetId,
  label,
  empty,
  renderEvent,
  period: { from, to },
}: HistoryProps & { period: AuditHistoryPeriod }) {
  const t = useTranslations("permissions.history");
  const { token } = useAuth();
  // The next page is the events recorded before the last one shown.
  const loadEvents = useCallback(
    async (activeToken: string, { limit }: PageRequest, shown: AuditHistoryEvent[]) =>
      (
        await fetchAuditHistory(
          activeToken,
          targetType,
          targetId,
          { from, to },
          limit,
          shown.at(-1)?.id,
        )
      ).items,
    [targetType, targetId, from, to],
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
        {from || to ? t("filter.noMatches") : empty}
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <ol role="list" aria-label={label}>
        {history.entries.map((event) =>
          renderEvent(event, (row) => {
            if (row) rows.current.set(event.id, row);
            else rows.current.delete(event.id);
          }),
        )}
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
