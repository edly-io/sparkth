"use client";

import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { ConfirmDialog } from "@/core/components/ui/ConfirmDialog";
import type { GroupMemberResponse } from "@/core/permissions/types";

/**
 * Asks before removing `member` from the group, warning when that is the signed-in user, and says so
 * if removing fails.
 */
export function RemoveMemberDialog({
  member,
  groupName,
  onConfirm,
  onClose,
}: {
  member: GroupMemberResponse;
  groupName: string;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}) {
  const t = useTranslations("permissions.groups.members.remove");
  const tForm = useTranslations("permissions.form");
  const { user } = useAuth();
  return (
    <ConfirmDialog
      title={t("title", { name: member.name, group: groupName })}
      description={
        <>
          {t("description", { name: member.name })}
          {member.user_id === user?.id && <strong className="mt-2 block">{t("ownAccess")}</strong>}
        </>
      }
      confirmLabel={t("confirm")}
      pendingLabel={t("pending")}
      cancelLabel={tForm("cancel")}
      errorMessage={t("failed")}
      onConfirm={onConfirm}
      onClose={onClose}
    />
  );
}
