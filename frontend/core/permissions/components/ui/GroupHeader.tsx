"use client";

import { GroupAvatar } from "@/core/permissions/components/ui/GroupAvatar";
import type { GroupResponse } from "@/core/permissions/types";

/** The top of a group's page: its name and description. */
export function GroupHeader({ group }: { group: GroupResponse }) {
  return (
    <header className="flex items-start gap-3">
      <GroupAvatar size="lg" />
      <div className="min-w-0 flex-1">
        <h1 className="text-2xl font-bold text-foreground sm:text-3xl">{group.name}</h1>
        {group.description && (
          <p className="mt-1 text-sm text-muted-foreground">{group.description}</p>
        )}
      </div>
    </header>
  );
}
