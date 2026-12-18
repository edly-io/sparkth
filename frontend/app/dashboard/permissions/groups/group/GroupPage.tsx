"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Pencil, Trash2, UserPlus } from "lucide-react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { ConfirmDialog } from "@/core/components/ui/ConfirmDialog";
import { PageSpinner } from "@/core/components/ui/Spinner";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/core/components/ui/Tabs";
import { addGroupMembers, deleteGroup, getGroup, updateGroup } from "@/core/permissions/client";
import { PermissionsBreadcrumb } from "@/core/permissions/components/layout/PermissionsBreadcrumb";
import { AddMembersDialog } from "@/core/permissions/components/ui/AddMembersDialog";
import { EditGroupDialog } from "@/core/permissions/components/ui/EditGroupDialog";
import { GroupHeader } from "@/core/permissions/components/ui/GroupHeader";
import { GroupHistoryEvent } from "@/core/permissions/components/ui/GroupHistoryEvent";
import { GroupMembers } from "@/core/permissions/components/ui/GroupMembers";
import { GroupRoles } from "@/core/permissions/components/ui/GroupRoles";
import { AuditHistory } from "@/core/permissions/components/ui/AuditHistory";
import { GROUP_TABS } from "@/core/permissions/constants";
import { useLoadById } from "@/core/permissions/hooks";
import { GROUPS_PATH, getAssignRoleToGroupPath, getGroupPath } from "@/core/permissions/paths";
import type { GroupTab, GroupUpdate } from "@/core/permissions/types";
import { useIdParam } from "@/lib/navigation/hooks";
import { usePermissionChecks } from "@/lib/permissions/hooks";

/**
 * A group's page: the group named by `id` in the address, open on the tab named by `tab`, else on
 * Members. It starts afresh when the address names another group, so nothing left open carries over.
 */
export default function GroupPage() {
  const groupId = useIdParam("id");
  const tabParam = useSearchParams()?.get("tab");
  const firstTab = GROUP_TABS.find((key) => key === tabParam) ?? "members";
  return <GroupDetails key={groupId} groupId={groupId} firstTab={firstTab} />;
}

/** A group, with the actions the viewer may take on it. Goes back to the groups after a delete. */
function GroupDetails({ groupId, firstTab }: { groupId: number | null; firstTab: GroupTab }) {
  const t = useTranslations("permissions.groups");
  const tPermissions = useTranslations("permissions");
  const router = useRouter();
  const { token } = useAuth();
  const { state, update } = useLoadById(token, groupId, getGroup, "group");
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [addingMembers, setAddingMembers] = useState(false);
  const [membersReloadKey, setMembersReloadKey] = useState(0);
  const [tab, setTab] = useState(firstTab);
  const groupScope = { scope: "group", scopeObjectId: String(groupId) };
  const [
    canEdit,
    canDelete,
    canRemoveMembers,
    canAddMembers,
    canReadUsers,
    canRevokeRoles,
    canAssignRoles,
    canReadHistory,
  ] = usePermissionChecks(groupId === null ? null : token, [
    { permission: "group.update", ...groupScope },
    { permission: "group.delete", ...groupScope },
    { permission: "group.member.remove", ...groupScope },
    { permission: "group.member.add", ...groupScope },
    { permission: "user.read", scope: "user" },
    { permission: "role.revoke", scope: "role" },
    { permission: "role.assign", scope: "role" },
    { permission: "audit.read", scope: "global" },
  ]).map((access) => access === "allowed");

  switch (state.status) {
    case "missing":
      return <Alert severity="warning">{t("detail.notFound")}</Alert>;
    case "failed":
      return <Alert severity="error">{t("detail.loadFailed")}</Alert>;
    case "loading":
      return <PageSpinner />;
  }
  if (!token) return null;
  const group = state.value;
  const counts = { members: group.member_count, roles: group.role_count };
  const tabs = canReadHistory ? GROUP_TABS : GROUP_TABS.filter((key) => key !== "history");
  const openTab = tab === "history" && !canReadHistory ? "members" : tab;
  const hasRoleAssignees = counts.members > 0 && counts.roles > 0;

  const saveChanges = async (changes: GroupUpdate) => {
    const updated = await updateGroup(token, group.id, changes);
    update((current) => (current.id === updated.id ? updated : current));
    setEditing(false);
  };

  const addMembers = async (userIds: number[]) => {
    await addGroupMembers(token, group.id, userIds);
    setAddingMembers(false);
    setMembersReloadKey((key) => key + 1);
    // Some users picked may already be members, so get the new count from the group.
    getGroup(token, group.id)
      .then((updated) => update((current) => (current.id === updated.id ? updated : current)))
      .catch((error: unknown) => console.error(`Reloading group ${group.id} failed:`, error));
  };

  // The address names the open tab, so a reload or a shared link opens on it.
  const switchTab = (key: GroupTab) => {
    setTab(key);
    router.replace(getGroupPath(group.id, key), { scroll: false });
  };

  const confirmDelete = async () => {
    await deleteGroup(token, group.id);
    setDeleting(false);
    router.push(GROUPS_PATH);
  };

  return (
    <div className="space-y-6">
      <PermissionsBreadcrumb
        parent={{ href: GROUPS_PATH, label: tPermissions("nav.groups") }}
        current={group.name}
      />
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <GroupHeader group={group} />
        </div>
        <div className="flex gap-2">
          {canEdit && (
            <Button
              variant="outline"
              size="sm"
              className="px-2.5 py-1 text-xs"
              onClick={() => setEditing(true)}
            >
              <Pencil className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
              {t("edit.button")}
            </Button>
          )}
          {canDelete && (
            <Button
              variant="outline-error"
              size="sm"
              className="px-2.5 py-1 text-xs"
              onClick={() => setDeleting(true)}
            >
              <Trash2 className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
              {t("delete.button")}
            </Button>
          )}
        </div>
      </div>
      <Tabs value={openTab} onValueChange={switchTab} className="space-y-6">
        <TabsList aria-label={t("detail.tabs.label")}>
          {tabs.map((key) => (
            <TabsTrigger key={key} value={key}>
              {key === "history"
                ? t("detail.tabs.history")
                : t(`detail.tabs.${key}`, { count: counts[key] })}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="members" className="space-y-4">
          <div className="flex items-center justify-between gap-4">
            <p className="text-sm text-muted-foreground">{t("members.intro")}</p>
            {canAddMembers && canReadUsers && (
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
            canRemove={canRemoveMembers}
            reloadKey={membersReloadKey}
            onRemoved={() =>
              update((current) => ({ ...current, member_count: current.member_count - 1 }))
            }
          />
        </TabsContent>
        <TabsContent value="roles" className="space-y-4">
          <div className="flex items-center justify-between gap-4">
            <p className="text-sm text-muted-foreground">{t("roles.intro")}</p>
            {/* The Assign role page needs `user.read` too, as it searches users. */}
            {canAssignRoles && canReadUsers && (
              <Button asChild size="sm" className="shrink-0">
                <Link href={getAssignRoleToGroupPath(group.id)}>
                  <UserPlus className="mr-1 h-4 w-4" aria-hidden="true" />
                  {tPermissions("assign.button")}
                </Link>
              </Button>
            )}
          </div>
          <GroupRoles
            groupId={group.id}
            roleCount={group.role_count}
            canRevoke={canRevokeRoles}
            onRevoked={() =>
              update((current) => ({ ...current, role_count: current.role_count - 1 }))
            }
          />
        </TabsContent>
        {canReadHistory && (
          <TabsContent value="history">
            <AuditHistory
              targetType="group"
              targetId={String(group.id)}
              label={t("detail.history.label")}
              empty={t("detail.history.empty")}
              renderMessage={(event) => <GroupHistoryEvent event={event} />}
            />
          </TabsContent>
        )}
      </Tabs>
      {editing && (
        <EditGroupDialog group={group} onSave={saveChanges} onClose={() => setEditing(false)} />
      )}
      {addingMembers && (
        <AddMembersDialog
          groupName={group.name}
          onAdd={addMembers}
          onClose={() => setAddingMembers(false)}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title={t("delete.title", { name: group.name })}
          description={hasRoleAssignees ? t("delete.holders", counts) : t("delete.nobody", counts)}
          confirmLabel={t("delete.confirm")}
          pendingLabel={t("delete.pending")}
          cancelLabel={tPermissions("form.cancel")}
          errorMessage={t("delete.failed")}
          onConfirm={confirmDelete}
          onClose={() => setDeleting(false)}
        />
      )}
    </div>
  );
}
