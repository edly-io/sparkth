"use client";

import { useTranslations } from "next-intl";
import { listGroups } from "@/core/permissions/client";
import { GroupList } from "@/core/permissions/components/ui/GroupList";
import { ListLoader } from "@/core/permissions/components/ui/ListLoader";

/** The Groups tab: the groups the signed-in user may read, with their member and role counts. */
export default function GroupsPage() {
  const t = useTranslations("permissions.groups");
  return (
    <ListLoader load={listGroups} empty={t("empty")} loadFailed={t("loadFailed")}>
      {(groups) => <GroupList groups={groups} />}
    </ListLoader>
  );
}
