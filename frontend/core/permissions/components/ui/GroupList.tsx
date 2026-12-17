"use client";

import { useTranslations } from "next-intl";
import { GroupAvatar } from "@/core/permissions/components/ui/GroupAvatar";
import type { GroupResponse } from "@/core/permissions/types";

/** The groups, each with its name, description and how many members and roles it has. */
export function GroupList({ groups }: { groups: GroupResponse[] }) {
  const t = useTranslations("permissions.groups");
  return (
    <ul
      aria-label={t("label")}
      className="divide-y divide-border rounded-lg border border-border bg-card"
    >
      {groups.map((group) => (
        <li key={group.id} className="flex items-center gap-4 px-4 py-3">
          <GroupAvatar />
          {/* Wraps apart from the avatar, so on a narrow row the counts drop under the name. */}
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-1">
            <div className="min-w-0 flex-1 basis-48 break-words">
              <p className="font-medium text-foreground">{group.name}</p>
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
