"use client";

import { Check } from "lucide-react";
import { useTranslations } from "next-intl";
import { twMerge } from "tailwind-merge";
import { ASSIGNMENT_STEPS } from "@/core/permissions/constants";
import type { AssignmentStep } from "@/core/permissions/types";

/** The steps of giving a role, with the `current` one marked and the ones before it ticked. */
export function StepList({ current }: { current: AssignmentStep }) {
  const t = useTranslations("permissions.assign.steps");
  const currentIndex = ASSIGNMENT_STEPS.indexOf(current);
  return (
    <ol
      aria-label={t("label")}
      className="mt-7 flex flex-wrap gap-3 rounded-xl border border-border bg-surface-variant/40 px-4 py-2.5 text-sm"
    >
      {ASSIGNMENT_STEPS.map((step, index) => {
        const isCurrent = index === currentIndex;
        const isFinished = index < currentIndex;
        return (
          <li
            key={step}
            aria-current={isCurrent ? "step" : undefined}
            className={twMerge(
              "flex flex-1 basis-44 items-center gap-2 font-medium text-muted-foreground",
              isCurrent && "font-semibold text-foreground",
            )}
          >
            <span
              className={twMerge(
                "flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-border bg-card text-xs font-bold",
                isCurrent && "border-foreground bg-foreground text-background",
                isFinished && "border-primary-600 bg-primary-600 text-white",
              )}
            >
              {isFinished ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : index + 1}
            </span>
            {t(step)}
            {isFinished && <span className="sr-only"> {t("finished")}</span>}
          </li>
        );
      })}
    </ol>
  );
}
