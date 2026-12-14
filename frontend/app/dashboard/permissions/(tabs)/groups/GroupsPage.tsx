"use client";

import { useTranslations } from "next-intl";
import { Alert } from "@/core/components/ui/Alert";
import { listGroups } from "@/core/permissions/client";
import { GroupHeader } from "@/core/permissions/components/ui/GroupHeader";
import { GroupList } from "@/core/permissions/components/ui/GroupList";
import { ListLoader } from "@/core/permissions/components/ui/ListLoader";
import type { GroupResponse } from "@/core/permissions/types";
import { useIdParam } from "@/lib/navigation/hooks";

/**
 * The Groups tab: every group the signed-in user may read, or, with `?group=` in the address,
 * that group beside the list.
 */
export default function GroupsPage() {
  const t = useTranslations("permissions.groups");
  const selectedGroupId = useIdParam("group");
  return (
    <ListLoader load={listGroups} empty={t("empty")} loadFailed={t("loadFailed")}>
      {(groups) => <GroupsLayout groups={groups} selectedGroupId={selectedGroupId} />}
    </ListLoader>
  );
}

// The full list, or the selected group beside a narrowed list; a group not in the list gets a note.
function GroupsLayout({
  groups,
  selectedGroupId,
}: {
  groups: GroupResponse[];
  selectedGroupId: number | null;
}) {
  const t = useTranslations("permissions.groups");
  const selectedGroup = groups.find((group) => group.id === selectedGroupId);
  if (!selectedGroup) {
    return (
      <div className="space-y-4">
        {selectedGroupId !== null && <Alert severity="warning">{t("notFound")}</Alert>}
        <GroupList groups={groups} />
      </div>
    );
  }
  return (
    <div className="flex items-start gap-6">
      <aside className="hidden w-72 shrink-0 sm:block">
        <GroupList groups={groups} selectedGroupId={selectedGroup.id} />
      </aside>
      <section className="min-w-0 flex-1">
        <GroupHeader group={selectedGroup} />
      </section>
    </div>
  );
}
