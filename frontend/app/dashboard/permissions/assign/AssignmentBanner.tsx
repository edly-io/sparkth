"use client";

import type { RefObject } from "react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { Alert } from "@/core/components/ui/Alert";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { RoleResponse, Scope } from "@/core/permissions/types";

interface AssignmentBannerProps {
  role: RoleResponse;
  assigneeNames: string[];
  scope: Scope;
  headingRef: RefObject<HTMLHeadingElement | null>;
  /** Where the link under the sentence leads, and its words. */
  returnTo: { href: string; label: string };
}

/** Says what was assigned. */
export function AssignmentBanner({
  role,
  assigneeNames,
  scope,
  headingRef,
  returnTo,
}: AssignmentBannerProps) {
  const t = useTranslations("permissions.assign.done");
  const format = useFormatter();
  return (
    // A status, not an alert: the page moves focus to the heading, which announces it.
    <Alert severity="success" role="status" className="mt-7">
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
    </Alert>
  );
}
