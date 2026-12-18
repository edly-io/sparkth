"use client";

import { useTranslations } from "next-intl";
import { ConfirmDialog } from "@/core/components/ui/ConfirmDialog";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { GroupRoleAssignmentResponse } from "@/core/permissions/types";

/** Asks before revoking a role from the group. */
export function RevokeRoleDialog({
  groupRole,
  where,
  onConfirm,
  onClose,
}: {
  groupRole: GroupRoleAssignmentResponse;
  /** Where the role applies, as the Revoke button names it. */
  where: string;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}) {
  const t = useTranslations("permissions.groups.roles.revoke");
  const tForm = useTranslations("permissions.form");
  const names = { role: formatRoleName(groupRole.role_name), group: groupRole.group_name };
  return (
    <ConfirmDialog
      title={t("title", names)}
      description={t("description", { ...names, where })}
      confirmLabel={t("confirm")}
      pendingLabel={t("pending")}
      cancelLabel={tForm("cancel")}
      errorMessage={t("failed")}
      onConfirm={onConfirm}
      onClose={onClose}
    />
  );
}
