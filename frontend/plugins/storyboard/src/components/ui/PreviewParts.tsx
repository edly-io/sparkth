"use client";

import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { HtmlPreview } from "@/plugins/storyboard/src/components/ui/HtmlPreview";

/** The text of the element a value was read from, beside the value. */
export function Source({ text }: { text: string }) {
  const t = useTranslations("storyboard.preview");
  return (
    <span className="text-xs text-neutral-500 dark:text-neutral-400">{t("source", { text })}</span>
  );
}

/** A small caption above a part of a block, such as the hints of a problem. */
export function Caption({ children }: { children: ReactNode }) {
  return <p className="text-xs font-medium text-neutral-500 dark:text-neutral-400">{children}</p>;
}

/** One `label: value` line, with the text the value was read from beside it when there is some. */
export function Line({
  label,
  value,
  source,
}: {
  label: string;
  value: string | number;
  source?: string;
}) {
  const t = useTranslations("storyboard.preview");
  return (
    <p className="text-sm">
      {t("labelled", { label, value })}
      {source && (
        <>
          {" "}
          <Source text={source} />
        </>
      )}
    </p>
  );
}

/** A list of the elements' html. */
export function HtmlList({ items }: { items: string[] }) {
  return (
    <ul className="list-disc space-y-1 pl-5">
      {items.map((html, index) => (
        <li key={index}>
          <HtmlPreview html={html} />
        </li>
      ))}
    </ul>
  );
}
