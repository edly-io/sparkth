"use client";

import type { RefObject } from "react";
import Link from "next/link";
import { Check } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { RoleResponse, Scope } from "@/core/permissions/types";

/** Says what was assigned. */
export function AssignmentBanner({
  role,
  assigneeNames,
  scope,
  headingRef,
  returnTo,
}: {
  role: RoleResponse;
  assigneeNames: string[];
  scope: Scope;
  headingRef: RefObject<HTMLHeadingElement | null>;
  /** Where the link under the sentence leads, and its words. */
  returnTo: { href: string; label: string };
}) {
  const t = useTranslations("permissions.assign.done");
  const format = useFormatter();
  return (
    <div className="mt-7 flex gap-3 rounded-xl border border-success-100 bg-success-50 px-4 py-4 dark:border-success-700/40 dark:bg-success-700/15">
      <Check className="mt-0.5 h-5 w-5 shrink-0 text-success-700" aria-hidden="true" />
      <div className="space-y-1">
        <h2 ref={headingRef} tabIndex={-1} className="font-semibold text-foreground outline-none">
          {t("title", {
            role: formatRoleName(role.name),
            assignees: format.list(assigneeNames),
            scope: scope.name,
            scopeObject: scope.object?.name ?? "",
          })}
        </h2>
        <p className="text-sm text-muted-foreground">{t("note")}</p>
        <Link
          href={returnTo.href}
          className="inline-block pt-1 text-sm font-semibold text-primary-700 underline hover:text-primary-800"
        >
          {returnTo.label}
        </Link>
      </div>
    </div>
  );
}
