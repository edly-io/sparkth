"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { twMerge } from "tailwind-merge";
import { GrantStatusIcon } from "@/core/permissions/components/ui/GrantStatusIcon";
import { RiskChips } from "@/core/permissions/components/ui/RiskChips";
import { RoleTypeBadge } from "@/core/permissions/components/ui/RoleBadges";
import { getRolePath } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { PermissionResponse, RoleResponse } from "@/core/permissions/types";

/** The permission column's width, narrower on small screens, as a CSS variable the table reads. */
const PERMISSION_COLUMN_WIDTH = "[--permission-column:200px] sm:[--permission-column:320px]";
/** The narrowest a role's column gets; when the roles need more than the page, the table scrolls sideways. */
const ROLE_COLUMN_MIN_WIDTH = 112;

/**
 * A table of permissions (rows) by roles (columns), named `caption`. Each cell says whether
 * the role is granted the permission; clicking a permission's label selects it.
 */
export function RoleComparisonGrid({
  caption,
  permissions,
  roles,
  selectedPermission,
  onSelectPermission,
}: {
  caption: string;
  permissions: PermissionResponse[];
  roles: RoleResponse[];
  /** The permission whose details are open, marked in its row. */
  selectedPermission: string | null;
  /** Called with a permission's name when its label is clicked. */
  onSelectPermission: (permission: string) => void;
}) {
  const t = useTranslations("permissions.roles.compare");
  const columns = roles.map((role) => ({ role, granted: new Set(role.permissions) }));
  const grantedToSomeRole = new Set(roles.flatMap((role) => role.permissions));

  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card">
      <table
        className={`${PERMISSION_COLUMN_WIDTH} w-full table-fixed border-separate border-spacing-0 text-sm`}
        style={{
          minWidth: `calc(var(--permission-column) + ${roles.length * ROLE_COLUMN_MIN_WIDTH}px)`,
        }}
      >
        <caption className="sr-only">{caption}</caption>
        <colgroup>
          <col style={{ width: "var(--permission-column)" }} />
          {roles.map((role) => (
            <col key={role.id} />
          ))}
        </colgroup>
        <thead>
          <tr className="bg-surface-variant text-left">
            <th
              scope="col"
              className="sticky left-0 border-r border-border bg-surface-variant px-4 py-3 font-semibold text-foreground"
            >
              {t("permission")}
            </th>
            {columns.map(({ role }) => (
              <th key={role.id} scope="col" className="px-4 py-3">
                <div className="flex flex-col items-center gap-1">
                  <Link
                    href={getRolePath(role.id)}
                    className="block max-w-full truncate font-semibold text-foreground hover:underline"
                  >
                    {formatRoleName(role.name)}
                  </Link>
                  <RoleTypeBadge role={role} />
                </div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {permissions.map(({ name, label, risks }) => (
            <tr
              key={name}
              className={name === selectedPermission ? "bg-primary-500/10" : undefined}
            >
              <th
                scope="row"
                aria-labelledby={`permission-label-${name}`}
                className={twMerge(
                  "sticky left-0 space-y-1 border-r border-t border-border bg-card px-4 py-3 text-left font-normal",
                  // Opaque, so the role cells scrolling under it stay hidden; matches the row's tint.
                  name === selectedPermission &&
                    "bg-[color-mix(in_srgb,var(--color-primary-500)_10%,var(--color-card))]",
                )}
              >
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <button
                    type="button"
                    id={`permission-label-${name}`}
                    title={label}
                    aria-expanded={name === selectedPermission}
                    onClick={() => onSelectPermission(name)}
                    className="max-w-full truncate text-left font-medium text-foreground hover:underline aria-expanded:text-primary-700 dark:aria-expanded:text-primary-300"
                  >
                    {label}
                  </button>
                  <RiskChips risks={risks} />
                </div>
                <code title={name} className="block truncate text-xs text-muted-foreground">
                  {name}
                </code>
                {!grantedToSomeRole.has(name) && (
                  <p className="text-xs text-muted-foreground">{t("noRole")}</p>
                )}
              </th>
              {columns.map(({ role, granted }) => (
                <td key={role.id} className="border-t border-border px-4 py-3">
                  <div className="flex justify-center">
                    <GrantStatusIcon granted={granted.has(name)} />
                    <span className="sr-only">
                      {granted.has(name) ? t("granted") : t("notGranted")}
                    </span>
                  </div>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
