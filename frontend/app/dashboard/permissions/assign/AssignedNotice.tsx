"use client";

import type { RefObject } from "react";
import Link from "next/link";
import { Check } from "lucide-react";
import { useTranslations } from "next-intl";
import { PEOPLE_AND_ACCESS_PATH } from "@/core/permissions/paths";
import type { AssignedSummary } from "@/core/permissions/types";

/** Says what was assigned, with a link back to People & access; `headingRef` takes the focus. */
export function AssignedNotice({
  assigned,
  headingRef,
}: {
  assigned: AssignedSummary;
  headingRef: RefObject<HTMLHeadingElement | null>;
}) {
  const t = useTranslations("permissions.assign.done");
  return (
    <div className="mt-7 flex gap-3 rounded-xl border border-success-100 bg-success-50 px-4 py-4 dark:border-success-700/40 dark:bg-success-700/15">
      <Check className="mt-0.5 h-5 w-5 shrink-0 text-success-700" aria-hidden="true" />
      <div className="space-y-1">
        <h2 ref={headingRef} tabIndex={-1} className="font-semibold text-foreground outline-none">
          {t("title", { ...assigned })}
        </h2>
        <p className="text-sm text-muted-foreground">{t("note")}</p>
        <Link
          href={PEOPLE_AND_ACCESS_PATH}
          className="inline-block pt-1 text-sm font-semibold text-primary-700 underline hover:text-primary-800"
        >
          {t("back")}
        </Link>
      </div>
    </div>
  );
}
