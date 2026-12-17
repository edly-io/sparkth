"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { GroupAvatar } from "@/core/permissions/components/ui/GroupAvatar";
import { getGroupPath } from "@/core/permissions/paths";
import type { GroupResponse } from "@/core/permissions/types";

/** The groups, each named by a link to its page, with its description and its member and role counts. */
export function GroupList({ groups }: { groups: GroupResponse[] }) {
  const t = useTranslations("permissions.groups");
  return (
    <ul
      aria-label={t("label")}
      className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-card"
    >
      {groups.map((group) => (
        <li
          key={group.id}
          className="relative flex items-center gap-4 px-4 py-3 focus-within:bg-surface-variant hover:bg-surface-variant"
        >
          <GroupAvatar />
          {/* Wraps apart from the avatar, so on a narrow row the counts drop under the name. */}
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-1">
            <div className="min-w-0 flex-1 basis-48 break-words">
              {/* The link covers the whole row, so the row opens the group wherever it is clicked. */}
              <Link
                href={getGroupPath(group.id)}
                className="font-medium text-foreground after:absolute after:inset-0"
              >
                {group.name}
              </Link>
              {group.description && (
                <p className="mt-1 text-sm text-muted-foreground">{group.description}</p>
              )}
            </div>
            <p className="whitespace-nowrap text-sm text-muted-foreground">
              {t("counts", { members: group.member_count, roles: group.role_count })}
            </p>
          </div>
        </li>
      ))}
    </ul>
  );
}
