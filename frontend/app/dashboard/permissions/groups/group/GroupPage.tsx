"use client";

import { useTranslations } from "next-intl";
import { Alert } from "@/core/components/ui/Alert";
import { Spinner } from "@/core/components/ui/Spinner";
import { PermissionsBreadcrumb } from "@/core/permissions/components/layout/PermissionsBreadcrumb";
import { GroupHeader } from "@/core/permissions/components/ui/GroupHeader";
import { GROUPS_PATH } from "@/core/permissions/paths";
import { useIdParam } from "@/lib/navigation/hooks";
import { useGroup } from "@/app/dashboard/permissions/groups/group/hooks";

/** A group's page: the group named by `id` in the address, under a trail back to the groups. */
export default function GroupPage() {
  const t = useTranslations("permissions.groups.detail");
  const tPermissions = useTranslations("permissions");
  const groupId = useIdParam("id");
  const state = useGroup(groupId);

  switch (state.status) {
    case "missing":
      return <Alert severity="warning">{t("notFound")}</Alert>;
    case "failed":
      return <Alert severity="error">{t("loadFailed")}</Alert>;
    case "loading":
      return (
        <div className="flex justify-center py-24">
          <Spinner />
        </div>
      );
  }

  return (
    <div className="space-y-6">
      <PermissionsBreadcrumb
        parent={{ href: GROUPS_PATH, label: tPermissions("nav.groups") }}
        current={state.group.name}
      />
      <GroupHeader group={state.group} />
    </div>
  );
}
