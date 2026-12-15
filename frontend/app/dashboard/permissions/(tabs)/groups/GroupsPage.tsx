"use client";

import { useState } from "react";
import { Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Button } from "@/core/components/ui/Button";
import { createGroup, listGroups } from "@/core/permissions/client";
import { CreateGroupDialog } from "@/core/permissions/components/ui/CreateGroupDialog";
import { GroupList } from "@/core/permissions/components/ui/GroupList";
import { ListLoader } from "@/core/permissions/components/ui/ListLoader";
import { getGroupPath } from "@/core/permissions/paths";
import type { GroupCreate } from "@/core/permissions/types";
import { usePermissionCheck } from "@/lib/permissions/hooks";

/**
 * The Groups tab: the groups the signed-in user may read, with their member and role counts, under
 * a line saying what a group is for. Those who may create groups get a Create group button; a new
 * group's page opens once created.
 */
export default function GroupsPage() {
  const t = useTranslations("permissions.groups");
  const router = useRouter();
  const { token } = useAuth();
  const canCreate = usePermissionCheck(token, "group.create", { scope: "global" }) === "allowed";
  const [creating, setCreating] = useState(false);

  const create = async (group: GroupCreate) => {
    if (!token) throw new Error("not signed in");
    const created = await createGroup(token, group);
    router.push(getGroupPath(created.id));
  };

  return (
    <>
      {canCreate && (
        <div className="mb-4 flex justify-end">
          <Button variant="outline" size="sm" className="py-2" onClick={() => setCreating(true)}>
            <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {t("create.button")}
          </Button>
        </div>
      )}
      {creating && <CreateGroupDialog onCreate={create} onClose={() => setCreating(false)} />}
      <ListLoader load={listGroups} empty={t("empty")} loadFailed={t("loadFailed")}>
        {(groups) => (
          <>
            <p className="mb-4 text-sm text-muted-foreground">{t("intro")}</p>
            <GroupList groups={groups} />
          </>
        )}
      </ListLoader>
    </>
  );
}
