"use client";

import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { useTranslations } from "next-intl";

/** The trail from the permissions section through `parent` to the `current` page. */
export function PermissionsBreadcrumb({
  parent,
  current,
}: {
  parent: { href: string; label: string };
  current: string;
}) {
  const t = useTranslations("permissions");
  return (
    <nav aria-label={t("breadcrumb")}>
      <ol className="flex items-center gap-1.5 text-sm text-muted-foreground">
        <li>{t("title")}</li>
        <li aria-hidden="true">
          <ChevronRight className="h-4 w-4" />
        </li>
        <li>
          <Link href={parent.href} className="hover:text-foreground">
            {parent.label}
          </Link>
        </li>
        <li aria-hidden="true">
          <ChevronRight className="h-4 w-4" />
        </li>
        <li aria-current="page" className="font-medium text-foreground">
          {current}
        </li>
      </ol>
    </nav>
  );
}
