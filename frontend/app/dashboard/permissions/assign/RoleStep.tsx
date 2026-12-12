"use client";

import { useState, type ReactNode } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { createRole } from "@/core/permissions/client";
import { CreateRoleDialog } from "@/core/permissions/components/ui/CreateRoleDialog";
import { RolePicker } from "@/core/permissions/components/ui/RolePicker";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { PermissionResponse, RoleCreate, RoleResponse } from "@/core/permissions/types";

interface RoleStepProps {
  /** Every role, the default ones included. */
  roles: RoleResponse[];
  /** Every permission, for a role created here to choose from. */
  permissions: PermissionResponse[];
  selectedRole: RoleResponse | null;
  onSelectedRoleChange: (role: RoleResponse) => void;
  canCreate: boolean;
  onRoleCreated: (role: RoleResponse) => void;
}

/** The step that picks the role to give, or creates one. */
export function RoleStep({
  roles,
  permissions,
  selectedRole,
  onSelectedRoleChange,
  canCreate,
  onRoleCreated,
}: RoleStepProps) {
  const t = useTranslations("permissions.assign");
  const format = useFormatter();
  const { token } = useAuth();
  const [creatingRole, setCreatingRole] = useState(false);
  // The default roles are not offered, since giving them changes nothing.
  const offeredRoles = roles.filter((offered) => !offered.is_default);
  const defaultRoleNames = roles
    .filter((offered) => offered.is_default)
    .map((offered) => formatRoleName(offered.name));

  const createAndSelectRole = async (newRole: RoleCreate) => {
    if (!token) throw new Error("not signed in");
    onRoleCreated(await createRole(token, newRole));
  };
  const createRoleButton = (chunks: ReactNode) => (
    <button
      type="button"
      onClick={() => setCreatingRole(true)}
      className="font-medium text-primary-700 underline hover:text-primary-800"
    >
      {chunks}
    </button>
  );

  return (
    <>
      <RolePicker roles={offeredRoles} selected={selectedRole} onChange={onSelectedRoleChange} />
      <p className="flex max-w-xl flex-wrap gap-x-1 text-[13px] text-muted-foreground">
        {defaultRoleNames.length > 0 && (
          <span>
            {t("role.defaultRolesNote", {
              roles: format.list(defaultRoleNames),
              count: defaultRoleNames.length,
            })}
          </span>
        )}
        {canCreate && <span>{t.rich("role.createRole", { button: createRoleButton })}</span>}
      </p>
      <CreateRoleDialog
        open={creatingRole}
        roles={roles}
        permissions={permissions}
        onCreate={createAndSelectRole}
        onClose={() => setCreatingRole(false)}
      />
    </>
  );
}
