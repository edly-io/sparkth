"use client";

import { useTranslations } from "next-intl";
import { AssigneeAvatar } from "@/core/permissions/components/ui/AssigneeAvatar";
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
        <li key={group.id} className="flex flex-wrap items-center gap-4 px-4 py-3">
          <AssigneeAvatar name={group.name} isGroup />
          <div className="min-w-0 flex-1">
            <p className="font-medium text-foreground">{group.name}</p>
            {group.description && (
              <p className="mt-1 text-sm text-muted-foreground">{group.description}</p>
            )}
          </div>
          <p className="whitespace-nowrap text-sm text-muted-foreground">
            {t("counts", { members: group.member_count, roles: group.role_count })}
          </p>
        </li>
      ))}
    </ul>
  );
}
