"use client";

import { useState } from "react";
import { UserPlus } from "lucide-react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Button } from "@/core/components/ui/Button";
import { addGroupMembers, getGroup } from "@/core/permissions/client";
import { AddMembersDialog } from "@/core/permissions/components/ui/AddMembersDialog";
import { GroupMembers } from "@/core/permissions/components/ui/GroupMembers";
import type { GroupResponse } from "@/core/permissions/types";

interface GroupMembersTabProps {
  /** The group whose members the tab shows. */
  group: GroupResponse;
  /** Whether the tab offers Add members. */
  canAdd: boolean;
  /** Whether each member's row offers Remove. */
  canRemove: boolean;
  /** Changes the group the page shows, such as its member count. */
  update: (next: (group: GroupResponse) => GroupResponse) => void;
}

/**
 * The Members tab of a group's page: what membership gives, Add members and the members.
 *
 * Adds the users picked to the group, then loads its members again.
 */
export function GroupMembersTab({ group, canAdd, canRemove, update }: GroupMembersTabProps) {
  const t = useTranslations("permissions.groups");
  const { token } = useAuth();
  const [addingMembers, setAddingMembers] = useState(false);
  const [membersReloadKey, setMembersReloadKey] = useState(0);

  const addMembers = async (userIds: number[]) => {
    if (!token) throw new Error("not signed in");
    await addGroupMembers(token, group.id, userIds);
    setAddingMembers(false);
    setMembersReloadKey((key) => key + 1);
    // Some users picked may already be members, so get the new count from the group.
    getGroup(token, group.id)
      .then((updated) => update((current) => (current.id === updated.id ? updated : current)))
      .catch((error: unknown) => console.error(`Reloading group ${group.id} failed:`, error));
  };

  return (
    <>
      <div className="flex items-center justify-between gap-4">
        <p className="text-sm text-muted-foreground">{t("members.intro")}</p>
        {canAdd && (
          <Button size="sm" className="shrink-0" onClick={() => setAddingMembers(true)}>
            <UserPlus className="mr-1 h-4 w-4" aria-hidden="true" />
            {t("members.add.button")}
          </Button>
        )}
      </div>
      <GroupMembers
        groupId={group.id}
        groupName={group.name}
        memberCount={group.member_count}
        canRemove={canRemove}
        reloadKey={membersReloadKey}
        onRemoved={() =>
          update((current) => ({ ...current, member_count: current.member_count - 1 }))
        }
      />
      {addingMembers && (
        <AddMembersDialog
          groupName={group.name}
          onAdd={addMembers}
          onClose={() => setAddingMembers(false)}
        />
      )}
    </>
  );
}
