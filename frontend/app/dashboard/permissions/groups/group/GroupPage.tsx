"use client";

import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Spinner } from "@/core/components/ui/Spinner";
import { getGroup } from "@/core/permissions/client";
import { PermissionsBreadcrumb } from "@/core/permissions/components/layout/PermissionsBreadcrumb";
import { GroupHeader } from "@/core/permissions/components/ui/GroupHeader";
import { useLoadById } from "@/core/permissions/hooks";
import { GROUPS_PATH } from "@/core/permissions/paths";
import { useIdParam } from "@/lib/navigation/hooks";

/** A group's page: the group named by `id` in the address, under a trail back to the groups. */
export default function GroupPage() {
  const t = useTranslations("permissions.groups.detail");
  const tPermissions = useTranslations("permissions");
  const { token } = useAuth();
  const groupId = useIdParam("id");
  const { state } = useLoadById(token, groupId, getGroup);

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
        current={state.value.name}
      />
      <GroupHeader group={state.value} />
    </div>
  );
}
