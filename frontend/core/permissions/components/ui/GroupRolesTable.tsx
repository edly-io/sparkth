"use client";

import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { useScopeLabel, type PagedListState } from "@/core/permissions/hooks";
import { getRolePath } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import { getStoredScope } from "@/core/permissions/scopes";
import type { GroupRoleAssignmentResponse } from "@/core/permissions/types";

/**
 * Moves focus to the element the ref is on. Outside the component, so React calls it only when an
 * element becomes the target.
 */
export function focusElement(element: HTMLElement | null) {
  element?.focus();
}

/** One role the group holds as a table row, with a button to revoke it when allowed. */
function GroupRoleRow({
  groupRole,
  isFocused,
  onRevoke,
}: {
  groupRole: GroupRoleAssignmentResponse;
  isFocused: boolean;
  onRevoke?: () => void;
}) {
  const t = useTranslations("permissions.groups.roles");
  const format = useFormatter();
  const getScopeLabel = useScopeLabel();
  const name = formatRoleName(groupRole.role_name);
  return (
    <tr
      ref={isFocused ? focusElement : undefined}
      tabIndex={-1}
      className="border-b border-border last:border-b-0"
    >
      <td className="px-4 py-3">
        <Link
          href={getRolePath(groupRole.role_id)}
          className="text-base font-medium text-foreground hover:underline"
        >
          {name}
        </Link>
      </td>
      <td className="px-4 py-3">
        <p className="font-medium text-foreground">{getScopeLabel(groupRole.scope)}</p>
        <code className="break-all text-xs text-muted-foreground">
          {getStoredScope(groupRole.scope, groupRole.scope_object_id)}
        </code>
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">
        {format.dateTime(new Date(groupRole.assigned_at), { dateStyle: "medium" })}
      </td>
      {onRevoke && (
        <td className="px-4 py-3 text-right">
          <Button
            variant="outline-error"
            size="sm"
            className="px-2.5 py-1 text-xs"
            aria-label={t("revoke.label", { role: name, group: groupRole.group_name })}
            onClick={onRevoke}
          >
            {t("revoke.button")}
          </Button>
        </td>
      )}
    </tr>
  );
}

/** The group's roles as a table, with a Revoke button on each row when allowed. */
export function GroupRolesTable({
  groupRoles,
  focusedId,
  onRevoke,
}: {
  groupRoles: GroupRoleAssignmentResponse[];
  /** The assignment whose row takes focus. */
  focusedId?: number;
  onRevoke?: (groupRole: GroupRoleAssignmentResponse) => void;
}) {
  const t = useTranslations("permissions.groups.roles");
  const tList = useTranslations("permissions.list");
  return (
    <div className="overflow-x-auto rounded-lg border border-border bg-card">
      <table aria-label={t("label")} className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-border bg-surface-variant/50 text-muted-foreground">
            <th scope="col" className="px-4 py-3 font-medium">
              {t("columns.role")}
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              {t("columns.where")}
            </th>
            <th scope="col" className="w-48 px-4 py-3 font-medium">
              {tList("since")}
            </th>
            {onRevoke && (
              <th scope="col" className="px-4 py-3">
                <span className="sr-only">{t("columns.actions")}</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {groupRoles.map((groupRole) => (
            <GroupRoleRow
              key={groupRole.id}
              groupRole={groupRole}
              isFocused={groupRole.id === focusedId}
              onRevoke={onRevoke && (() => onRevoke(groupRole))}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Says how many of the group's roles show, with Show more when more remain. */
export function GroupRolesFooter({
  list,
  roleCount,
  isFocused,
  onShowMore,
}: {
  list: Extract<PagedListState<GroupRoleAssignmentResponse>, { status: "loaded" }>;
  roleCount: number;
  isFocused: boolean;
  onShowMore: () => void;
}) {
  const t = useTranslations("permissions.groups.roles");
  const tList = useTranslations("permissions.list");
  return (
    <>
      {list.more === "failed" && <Alert severity="error">{tList("moreFailed")}</Alert>}
      {(list.entries.length > 0 || list.hasNextPage) && (
        <div className="flex items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">
            {t("showing", { shown: list.entries.length, total: roleCount })}
          </p>
          {list.hasNextPage && (
            <Button
              ref={isFocused ? focusElement : undefined}
              variant="outline"
              size="sm"
              loading={list.more === "loading"}
              onClick={onShowMore}
            >
              {tList("more")}
            </Button>
          )}
        </div>
      )}
    </>
  );
}
