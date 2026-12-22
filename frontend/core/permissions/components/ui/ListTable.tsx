"use client";

import type { ReactNode } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { twMerge } from "tailwind-merge";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import type { PagedListState } from "@/core/permissions/hooks";

/** A column of a list table. */
export interface ListColumn {
  label: string;
  className?: string;
}

/** A button at the end of each row of a list table, such as Remove or Revoke. */
export interface ListRowAction<T> {
  /** The header of its column, read only by screen readers. */
  header: string;
  button: string;
  /** The button's name for screen readers, naming the row's entry. */
  getLabel: (entry: T) => string;
  onClick: (entry: T) => void;
}

/** The cell naming who a row is about, with their avatar. */
export function NameCell({
  avatar,
  name,
  detail,
}: {
  avatar: ReactNode;
  name: string;
  detail: string;
}) {
  return (
    <td className="px-4 py-3">
      <div className="flex items-center gap-3">
        {avatar}
        <div>
          <p className="text-base font-medium text-foreground">{name}</p>
          <p className="text-muted-foreground">{detail}</p>
        </div>
      </div>
    </td>
  );
}

/** A cell with a date, such as when a member joined. */
export function DateCell({ date }: { date: string }) {
  const format = useFormatter();
  return (
    <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">
      {format.dateTime(new Date(date), { dateStyle: "medium" })}
    </td>
  );
}

/** A table of a list's entries, with an action button on each row when given one. */
export function ListTable<T>({
  label,
  columns,
  entries,
  getKey,
  getRowRef,
  renderCells,
  action,
}: {
  label: string;
  columns: ListColumn[];
  entries: T[];
  getKey: (entry: T) => string;
  getRowRef: (key: string) => (row: HTMLElement | null) => void;
  renderCells: (entry: T) => ReactNode;
  action?: ListRowAction<T>;
}) {
  return (
    <div className="overflow-x-auto rounded-lg border border-border bg-card">
      <table aria-label={label} className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-border bg-surface-variant/50 text-muted-foreground">
            {columns.map((column, index) => (
              <th
                // The columns never change order.
                key={index}
                scope="col"
                className={twMerge("px-4 py-3 font-medium", column.className)}
              >
                {column.label}
              </th>
            ))}
            {action && (
              <th scope="col" className="px-4 py-3">
                <span className="sr-only">{action.header}</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {entries.map((entry) => {
            const key = getKey(entry);
            return (
              <tr
                key={key}
                ref={getRowRef(key)}
                tabIndex={-1}
                className="border-b border-border last:border-b-0"
              >
                {renderCells(entry)}
                {action && (
                  <td className="px-4 py-3 text-right">
                    <Button
                      variant="outline-error"
                      size="sm"
                      className="px-2.5 py-1 text-xs"
                      aria-label={action.getLabel(entry)}
                      onClick={() => action.onClick(entry)}
                    >
                      {action.button}
                    </Button>
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** The parts of a loaded list the footer needs. */
type FooterListState = Pick<
  Extract<PagedListState<unknown>, { status: "loaded" }>,
  "hasNextPage" | "more"
>;

/** Under a list: how many entries show, with Show more while more remain. */
export function ListFooter({
  summary,
  list,
  onShowMore,
  showMoreRef,
}: {
  summary: string;
  list: FooterListState;
  onShowMore: () => void;
  showMoreRef?: (button: HTMLElement | null) => void;
}) {
  const t = useTranslations("permissions.list");
  return (
    <>
      {list.more === "failed" && <Alert severity="error">{t("moreFailed")}</Alert>}
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">{summary}</p>
        {list.hasNextPage && (
          <Button
            ref={showMoreRef}
            variant="outline"
            size="sm"
            loading={list.more === "loading"}
            onClick={onShowMore}
          >
            {t("more")}
          </Button>
        )}
      </div>
    </>
  );
}
