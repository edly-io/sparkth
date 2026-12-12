"use client";

import { useMemo } from "react";
import { useTranslations } from "next-intl";
import { Alert } from "@/core/components/ui/Alert";
import { ScopePicker } from "@/core/permissions/components/ui/ScopePicker";
import { getObjectsByScope, getRoleScopes } from "@/core/permissions/scopes";
import type {
  GroupResponse,
  PermissionResponse,
  RoleResponse,
  Scope,
} from "@/core/permissions/types";
import type { PluginState } from "@/core/plugins/types";

interface ScopeStepProps {
  /** The role being given, whose permissions decide the scopes offered. */
  role: RoleResponse | null;
  /** Every permission, with the scopes each can be granted at. */
  permissions: PermissionResponse[];
  /** The roles loaded with the page, which a role scope can name. */
  roles: RoleResponse[];
  /** The roles created on this page, which a role scope can name too. */
  createdRoles: RoleResponse[];
  groups: GroupResponse[];
  /** The plugins a plugin scope can name, or null when they could not be loaded. */
  plugins: PluginState[] | null;
  scope: Scope | null;
  onScopeChange: (scope: Scope) => void;
}

/** The step that picks where the role applies. */
export function ScopeStep({
  role,
  permissions,
  roles,
  createdRoles,
  groups,
  plugins,
  scope,
  onScopeChange,
}: ScopeStepProps) {
  const t = useTranslations("permissions.assign");
  // Memoised so a scope's search keeps its highlight between renders.
  const objectsByScope = useMemo(
    () => getObjectsByScope(groups, [...roles, ...createdRoles], plugins),
    [groups, roles, createdRoles, plugins],
  );

  return (
    <>
      <ScopePicker
        scopes={role ? getRoleScopes(role, permissions) : []}
        objects={objectsByScope}
        value={scope}
        onChange={onScopeChange}
      />
      {scope?.name === "plugin" && plugins === null && (
        <Alert severity="error" className="max-w-xl">
          {t("scope.plugins.loadFailed")}
        </Alert>
      )}
    </>
  );
}
