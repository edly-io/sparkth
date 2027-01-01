"use client";

import Link from "next/link";
import { UserPlus } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/core/components/ui/Button";
import { GroupRoles } from "@/core/permissions/components/ui/GroupRoles";
import { getAssignRoleToGroupPath } from "@/core/permissions/paths";
import type { GroupResponse } from "@/core/permissions/types";

interface GroupRolesTabProps {
  /** The group whose roles the tab shows. */
  group: GroupResponse;
  /** Whether the tab offers Assign role. */
  canAssign: boolean;
  /** Whether each role's row offers Revoke. */
  canRevoke: boolean;
  /** Changes the group the page shows, such as its role count. */
  update: (next: (group: GroupResponse) => GroupResponse) => void;
}

/** The Roles tab of a group's page: what its roles give, Assign role and the roles. */
export function GroupRolesTab({ group, canAssign, canRevoke, update }: GroupRolesTabProps) {
  const t = useTranslations("permissions.groups");
  const tPermissions = useTranslations("permissions");

  return (
    <>
      <div className="flex items-center justify-between gap-4">
        <p className="text-sm text-muted-foreground">{t("roles.intro")}</p>
        {canAssign && (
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
        canRevoke={canRevoke}
        onRevoked={() => update((current) => ({ ...current, role_count: current.role_count - 1 }))}
      />
    </>
  );
}
