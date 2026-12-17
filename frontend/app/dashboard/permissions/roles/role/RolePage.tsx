"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Copy, Pencil, Trash2, UserPlus } from "lucide-react";
import { useTranslations } from "next-intl";
import { useRoleEditor } from "@/app/dashboard/permissions/roles/role/hooks";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { PageSpinner, SectionSpinner } from "@/core/components/ui/Spinner";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/core/components/ui/Tabs";
import { createRole, deleteRole } from "@/core/permissions/client";
import { PermissionsBreadcrumb } from "@/core/permissions/components/layout/PermissionsBreadcrumb";
import { CreateRoleDialog } from "@/core/permissions/components/ui/CreateRoleDialog";
import { DeleteRoleDialog } from "@/core/permissions/components/ui/DeleteRoleDialog";
import { EditRoleDialog } from "@/core/permissions/components/ui/EditRoleDialog";
import { RiskChips } from "@/core/permissions/components/ui/RiskChips";
import { RoleAssignees } from "@/core/permissions/components/ui/RoleAssignees";
import { History } from "@/core/permissions/components/ui/History";
import { RoleHistoryEvent } from "@/core/permissions/components/ui/RoleHistoryEvent";
import { AutomaticRoleBadge, RoleTypeBadge } from "@/core/permissions/components/ui/RoleBadges";
import { RolePermissionList } from "@/core/permissions/components/ui/RolePermissionList";
import { usePermissionList, useRoleAccess } from "@/core/permissions/hooks";
import { ROLES_PATH, getAssignRolePath, getRolePath } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { RoleCreate } from "@/core/permissions/types";
import { useIdParam } from "@/lib/navigation/hooks";
import { usePermissionCheck } from "@/lib/permissions/hooks";

/** The role page's tabs, in the order shown. */
const TABS = ["permissions", "assignees", "history"] as const;

/**
 * One role's page, for the role named by `?id=`. It starts afresh when the address names another
 * role, so nothing left open carries over.
 */
export default function RolePage() {
  const roleId = useIdParam("id");
  return <RoleDetails key={roleId} roleId={roleId} />;
}

/**
 * One role's heading and actions, then its permissions, its assignees and its history on tabs. The
 * history tab shows only on a custom role, to someone who can read the audit log. What the
 * signed-in user may do decides the actions and edits it offers.
 */
function RoleDetails({ roleId }: { roleId: number | null }) {
  const t = useTranslations("permissions.roles.detail");
  const tPermissions = useTranslations("permissions");
  const { token } = useAuth();
  const router = useRouter();
  const { state, changed, setChecked, saveChecked, saveDetails } = useRoleEditor(roleId);
  const [editing, setEditing] = useState(false);
  const [duplicating, setDuplicating] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [tab, setTab] = useState<(typeof TABS)[number]>("permissions");
  const { canCreate, canChange, canDelete, canRevoke, canAssign } = useRoleAccess(
    roleId === null ? null : token,
    roleId ?? undefined,
  );
  const { permissionList, load: loadPermissionList } = usePermissionList(token);
  const canReadHistory =
    usePermissionCheck(roleId === null ? null : token, "audit.read", { scope: "global" }) ===
    "allowed";

  useEffect(() => loadPermissionList(), [loadPermissionList]);

  switch (state.status) {
    case "missing":
      return <Alert severity="warning">{t("notFound")}</Alert>;
    case "failed":
      return <Alert severity="error">{t("loadFailed")}</Alert>;
    case "loading":
      return <PageSpinner />;
  }

  const { role, checked, saveStatus } = state;
  const name = formatRoleName(role.name);
  const canEdit = canChange && !role.is_builtin;
  const showHistory = canReadHistory && !role.is_builtin;
  const tabs = showHistory ? TABS : TABS.filter((key) => key !== "history");
  const openTab = tab === "history" && !showHistory ? "permissions" : tab;

  const createDuplicate = async (duplicate: RoleCreate) => {
    if (!token) throw new Error("not signed in");
    const created = await createRole(token, duplicate);
    router.push(getRolePath(created.id));
  };

  const confirmDelete = async () => {
    if (!token) throw new Error("not signed in");
    await deleteRole(token, role.id);
    setDeleting(false);
    router.push(ROLES_PATH);
  };

  return (
    <div className="space-y-6">
      <PermissionsBreadcrumb
        parent={{ href: ROLES_PATH, label: tPermissions("nav.roles") }}
        current={name}
      />
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold text-foreground sm:text-3xl">{name}</h1>
          <div className="flex flex-wrap gap-1.5">
            <RoleTypeBadge role={role} />
            {role.is_default && <AutomaticRoleBadge />}
          </div>
          <div className="ml-auto flex flex-wrap gap-2">
            {canAssign && !role.is_default && (
              <Button asChild variant="outline" size="sm" className="px-2.5 py-1 text-xs">
                <Link href={getAssignRolePath(role.id)}>
                  <UserPlus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                  {tPermissions("assign.title")}
                </Link>
              </Button>
            )}
            {canEdit && (
              <Button
                variant="outline"
                size="sm"
                className="px-2.5 py-1 text-xs"
                onClick={() => setEditing(true)}
              >
                <Pencil className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                {t("edit")}
              </Button>
            )}
            {canCreate && (
              <Button
                variant="outline"
                size="sm"
                className="px-2.5 py-1 text-xs"
                onClick={() => setDuplicating(true)}
              >
                <Copy className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                {t("duplicate")}
              </Button>
            )}
            {canDelete && !role.is_builtin && (
              <Button
                variant="outline-error"
                size="sm"
                className="px-2.5 py-1 text-xs"
                onClick={() => setDeleting(true)}
              >
                <Trash2 className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                {t("delete")}
              </Button>
            )}
          </div>
        </div>
        {role.description && <p className="text-sm text-muted-foreground">{role.description}</p>}
        <RiskChips risks={role.risks} />
      </header>
      <CreateRoleDialog
        open={duplicating}
        roles={[role]}
        duplicateOf={role}
        onCreate={createDuplicate}
        onClose={() => setDuplicating(false)}
      />
      {deleting && (
        <DeleteRoleDialog
          role={role}
          onConfirm={confirmDelete}
          onClose={() => setDeleting(false)}
        />
      )}
      <EditRoleDialog
        open={editing}
        role={role}
        onSave={saveDetails}
        onClose={() => setEditing(false)}
      />
      <Tabs value={openTab} onValueChange={setTab} className="space-y-6">
        <TabsList aria-label={t("tabs.label")}>
          {tabs.map((key) => (
            <TabsTrigger key={key} value={key}>
              {t(`tabs.${key}`)}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="assignees">
          <RoleAssignees roleId={role.id} canRemove={canRevoke} />
        </TabsContent>
        <TabsContent value="permissions">
          {permissionList.status === "loading" && (
            <SectionSpinner label={t("permissionsLoading")} />
          )}
          {permissionList.status === "failed" && (
            <Alert severity="error">{t("permissionsFailed")}</Alert>
          )}
          {permissionList.status === "loaded" && (
            <RolePermissionList
              permissions={permissionList.permissions}
              checked={checked}
              onChange={!canEdit || saveStatus === "saving" ? undefined : setChecked}
              actions={
                canEdit && (
                  <>
                    {saveStatus === "failed" && (
                      <p role="alert" className="text-sm text-error-600">
                        {t("saveFailed")}
                      </p>
                    )}
                    {saveStatus === "saved" && (
                      <p role="status" className="text-sm text-success-700 dark:text-success-300">
                        {t("saved")}
                      </p>
                    )}
                    <Button
                      size="sm"
                      loading={saveStatus === "saving"}
                      disabled={!changed}
                      onClick={saveChecked}
                    >
                      {t("save")}
                    </Button>
                  </>
                )
              }
            />
          )}
        </TabsContent>
        {showHistory && (
          <TabsContent value="history">
            <History
              targetType="role"
              targetId={String(role.id)}
              label={t("history.label")}
              empty={t("history.empty")}
              renderEvent={(event, ref) => (
                <RoleHistoryEvent
                  key={event.id}
                  ref={ref}
                  event={event}
                  permissions={permissionList.status === "loaded" ? permissionList.permissions : []}
                />
              )}
            />
          </TabsContent>
        )}
      </Tabs>
    </div>
  );
}
