"use client";

import { useTranslations } from "next-intl";
import { ConfirmDialog } from "@/core/components/ui/ConfirmDialog";
import { useScopeLabel } from "@/core/permissions/hooks";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { GroupRoleAssignmentResponse } from "@/core/permissions/types";

/** Asks before revoking `groupRole` from the group, and says so if revoking fails. */
export function RevokeRoleDialog({
  groupRole,
  onConfirm,
  onClose,
}: {
  groupRole: GroupRoleAssignmentResponse;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}) {
  const t = useTranslations("permissions.groups.roles.revoke");
  const tForm = useTranslations("permissions.form");
  const getScopeLabel = useScopeLabel();
  const names = { role: formatRoleName(groupRole.role_name), group: groupRole.group_name };
  return (
    <ConfirmDialog
      title={t("title", names)}
      description={t("description", { ...names, where: getScopeLabel(groupRole.scope) })}
      confirmLabel={t("confirm")}
      pendingLabel={t("pending")}
      cancelLabel={tForm("cancel")}
      errorMessage={t("failed")}
      onConfirm={onConfirm}
      onClose={onClose}
    />
  );
}
