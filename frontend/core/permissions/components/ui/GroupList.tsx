"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { GroupAvatar } from "@/core/permissions/components/ui/GroupAvatar";
import { getGroupPath } from "@/core/permissions/paths";
import type { GroupResponse } from "@/core/permissions/types";

/**
 * The groups, each a link to its page, with its member and role counts.
 * With a group selected, it marks that group, leaves the descriptions out and puts the counts
 * under each name.
 */
export function GroupList({
  groups,
  selectedGroupId,
}: {
  groups: GroupResponse[];
  selectedGroupId?: number;
}) {
  const t = useTranslations("permissions.groups");
  const isGroupSelected = selectedGroupId !== undefined;
  return (
    <ul
      aria-label={t("label")}
      className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-card"
    >
      {groups.map((group) => (
        <li key={group.id}>
          <Link
            href={getGroupPath(group.id)}
            aria-current={group.id === selectedGroupId ? "page" : undefined}
            className="flex flex-wrap items-center gap-4 px-4 py-3 hover:bg-surface-variant aria-[current=page]:bg-primary-50 dark:aria-[current=page]:bg-primary-900/30"
          >
            <GroupAvatar />
            <div className="min-w-0 flex-1">
              <p className="font-medium text-foreground">{group.name}</p>
              {isGroupSelected ? (
                <GroupCounts group={group} />
              ) : (
                group.description && (
                  <p className="mt-1 text-sm text-muted-foreground">{group.description}</p>
                )
              )}
            </div>
            {!isGroupSelected && <GroupCounts group={group} />}
          </Link>
        </li>
      ))}
    </ul>
  );
}

function GroupCounts({ group }: { group: GroupResponse }) {
  const t = useTranslations("permissions.groups");
  return (
    <p className="whitespace-nowrap text-sm text-muted-foreground">
      {t("counts", { members: group.member_count, roles: group.role_count })}
    </p>
  );
}
