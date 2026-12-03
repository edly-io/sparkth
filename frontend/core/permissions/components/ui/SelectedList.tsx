"use client";

import { X } from "lucide-react";
import { useTranslations } from "next-intl";

/**
 * The users or groups picked so far, under how many there are, each with a button that takes it off
 * the list. Shows nothing until something is picked.
 */
export function SelectedList<T extends { id: number; name: string }>({
  label,
  items,
  onUnselect,
}: {
  label: string;
  items: readonly T[];
  onUnselect: (item: T) => void;
}) {
  const t = useTranslations("permissions.assign.selection");
  if (items.length === 0) return null;

  return (
    <div className="space-y-2">
      <p className="text-sm font-medium text-foreground">{t("title", { count: items.length })}</p>
      <ul aria-label={label} className="flex flex-wrap gap-2">
        {items.map((item) => (
          <li
            key={item.id}
            className="inline-flex items-center gap-1 rounded-full border border-border bg-surface-variant py-1 pl-3 pr-1 text-sm font-medium text-foreground"
          >
            {item.name}
            <button
              type="button"
              aria-label={t("unselectLabel", { name: item.name })}
              onClick={() => onUnselect(item)}
              className="flex h-7 w-7 items-center justify-center rounded-full text-muted-foreground hover:bg-card"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Marks an option in a picker's list that is already on the selected list. */
export function AddedMark() {
  const t = useTranslations("permissions.assign.selection");
  return <span className="text-[13px] text-muted-foreground">{t("added")}</span>;
}
