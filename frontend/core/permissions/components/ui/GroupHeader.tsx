"use client";

import Link from "next/link";
import { ArrowLeft, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { GroupAvatar } from "@/core/permissions/components/ui/GroupAvatar";
import { GROUPS_PATH } from "@/core/permissions/paths";
import type { GroupResponse } from "@/core/permissions/types";

/** The top of an open group: its name and description, and a link back to all the groups. */
export function GroupHeader({ group }: { group: GroupResponse }) {
  const t = useTranslations("permissions.groups.header");
  return (
    <header className="space-y-3">
      <Link
        href={GROUPS_PATH}
        className="inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-muted-foreground hover:text-foreground sm:hidden"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        {t("showAll")}
      </Link>
      <div className="flex items-start gap-3">
        <GroupAvatar size="lg" />
        <div className="min-w-0 flex-1">
          <h2 className="text-2xl font-bold text-foreground">{group.name}</h2>
          {group.description && (
            <p className="mt-1 text-sm text-muted-foreground">{group.description}</p>
          )}
        </div>
        <Link
          href={GROUPS_PATH}
          aria-label={t("showAll")}
          className="hidden h-11 w-11 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-surface-variant hover:text-foreground sm:flex"
        >
          <X className="h-5 w-5" aria-hidden="true" />
        </Link>
      </div>
    </header>
  );
}
