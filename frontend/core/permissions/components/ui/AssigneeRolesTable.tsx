"use client";

import { useState } from "react";
import Link from "next/link";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { Avatar } from "@/core/components/ui/Avatar";
import { Button } from "@/core/components/ui/Button";
import type { AssigneeRoles } from "@/core/permissions/assignees";
import { Badge } from "@/core/permissions/components/ui/Badge";
import { AutomaticRoleBadge } from "@/core/permissions/components/ui/RoleBadges";
import { useScopeLabel } from "@/core/permissions/hooks";
import { getRolePath } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import { getPluginScope, getStoredScope } from "@/core/permissions/scopes";
import type { RoleAssignmentResponse } from "@/core/permissions/types";

/** One assignee's rows: their own, and under it one per role once opened. */
function AssigneeRows({
  assignee,
  rowRef,
  onRevoke,
}: {
  /** The assignee the rows are about. */
  assignee: AssigneeRoles;
  /** The ref of the assignee's own row. */
  rowRef: (row: HTMLElement | null) => void;
  /** Adds Revoke to the roles a user granted, and is told which one was chosen. */
  onRevoke?: (assignment: RoleAssignmentResponse) => void;
}) {
  const t = useTranslations("permissions.people");
  const tList = useTranslations("permissions.list");
  const format = useFormatter();
  const getScopeLabel = useScopeLabel();
  const [isOpen, setIsOpen] = useState(false);

  // Each role once, with the scopes the assignee holds it at.
  const scopesByRole = new Map<string, Set<string>>();
  for (const { role_name, scope, scope_object_id } of assignee.assignments) {
    const scopes = scopesByRole.get(role_name) ?? new Set<string>();
    scopesByRole.set(role_name, scopes.add(getStoredScope(scope, scope_object_id)));
  }

  return (
    <tbody aria-label={assignee.name} className="border-t border-border">
      <tr ref={rowRef} tabIndex={-1}>
        <td className="py-1 pl-0.5">
          <Button
            variant="ghost"
            size="icon"
            aria-expanded={isOpen}
            aria-label={t(isOpen ? "hideRoles" : "showRoles", { name: assignee.name })}
            onClick={() => setIsOpen(!isOpen)}
          >
            {isOpen ? (
              <ChevronDown className="h-4 w-4" aria-hidden="true" />
            ) : (
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            )}
          </Button>
        </td>
        <th scope="row" className="px-4 py-3 font-normal">
          <div className="flex items-center gap-3">
            <Avatar name={assignee.name} />
            <div className="min-w-0 break-words">
              <p className="font-semibold text-foreground">{assignee.name}</p>
              <p className="text-xs text-muted-foreground">@{assignee.username}</p>
            </div>
          </div>
        </th>
        <td colSpan={onRevoke ? 4 : 3} className="px-4 py-3">
          <div className="flex flex-wrap gap-1.5">
            {[...scopesByRole].map(([roleName, scopes]) => (
              <Badge
                key={roleName}
                className="bg-neutral-200 text-neutral-700 dark:bg-neutral-700 dark:text-neutral-100"
              >
                {scopes.size > 1
                  ? t("roleScopes", { role: formatRoleName(roleName), count: scopes.size })
                  : formatRoleName(roleName)}
              </Badge>
            ))}
          </div>
        </td>
      </tr>
      {isOpen && (
        <tr className="border-t border-border bg-surface-variant text-muted-foreground">
          <td />
          <th scope="col" className="px-4 py-2 font-medium">
            {t("role")}
          </th>
          <th scope="col" className="px-4 py-2 font-medium">
            {t("where")}
          </th>
          <th scope="col" className="px-4 py-2 font-medium">
            {t("how")}
          </th>
          <th scope="col" className="px-4 py-2 font-medium">
            {tList("since")}
          </th>
          {onRevoke && (
            <th scope="col" className="px-4 py-2">
              <span className="sr-only">{tList("actions")}</span>
            </th>
          )}
        </tr>
      )}
      {isOpen &&
        assignee.assignments.map((assignment) => (
          <tr
            key={`${assignment.source}-${assignment.id}`}
            className="border-t border-border bg-surface-variant/50"
          >
            <td />
            <th scope="row" className="px-4 py-2.5 font-normal">
              <Link
                href={getRolePath(assignment.role_id)}
                className="font-medium text-foreground hover:underline"
              >
                {formatRoleName(assignment.role_name)}
              </Link>
            </th>
            <td className="px-4 py-2.5">
              <p className="font-medium text-foreground">{getScopeLabel(assignment.scope)}</p>
              {/* A plugin scope's object id, such as a conversation's, means nothing to a reader. */}
              {getPluginScope(assignment.scope) === null && (
                <code className="break-all text-xs text-muted-foreground">
                  {getStoredScope(assignment.scope, assignment.scope_object_id)}
                </code>
              )}
            </td>
            <td className="px-4 py-2.5">
              {assignment.source === "user" && (
                <Badge className="bg-neutral-200 text-neutral-700 dark:bg-neutral-700 dark:text-neutral-100">
                  {t("sources.user")}
                </Badge>
              )}
              {assignment.source === "system" && <AutomaticRoleBadge />}
              {assignment.source === "group" && (
                <>
                  <Badge className="bg-neutral-200 text-neutral-700 dark:bg-neutral-700 dark:text-neutral-100">
                    {t("sources.group")}
                  </Badge>
                  <p className="mt-1 text-xs text-muted-foreground">{assignment.group_name}</p>
                </>
              )}
            </td>
            <td className="whitespace-nowrap px-4 py-2.5 text-muted-foreground">
              {format.dateTime(new Date(assignment.assigned_at), { dateStyle: "medium" })}
            </td>
            {onRevoke && (
              <td className="px-4 py-2.5 text-right">
                {assignment.source === "user" && (
                  <Button
                    variant="outline-error"
                    size="sm"
                    className="border px-2 py-1 text-xs"
                    aria-label={t("revoke.label", {
                      role: formatRoleName(assignment.role_name),
                      name: assignee.name,
                    })}
                    onClick={() => onRevoke(assignment)}
                  >
                    {t("revoke.button")}
                  </Button>
                )}
              </td>
            )}
          </tr>
        ))}
    </tbody>
  );
}

/**
 * A table of assignees, one row each; opening a row lists the roles that assignee holds in the rows
 * under it.
 */
export function AssigneeRolesTable({
  assignees,
  getRowRef,
  onRevoke,
}: {
  /** The assignees to list, in the order shown. */
  assignees: AssigneeRoles[];
  /** Gives the ref of an assignee's own row, by their id as the key. */
  getRowRef: (key: string) => (row: HTMLElement | null) => void;
  /** Adds Revoke to the roles a user granted, and is told which one was chosen. */
  onRevoke?: (assignment: RoleAssignmentResponse) => void;
}) {
  const t = useTranslations("permissions.people");

  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card">
      {/* Fixed column widths, so opening a row does not move the columns. */}
      <table className="w-full min-w-[56rem] table-fixed text-left text-sm">
        <caption className="sr-only">{t("caption")}</caption>
        <colgroup>
          <col className="w-12" />
          <col className="w-[28%]" />
          <col />
          <col className="w-[26%]" />
          <col className="w-32" />
          {onRevoke && <col className="w-24" />}
        </colgroup>
        <thead className="bg-surface-variant text-muted-foreground">
          <tr>
            <th scope="col" className="py-3">
              <span className="sr-only">{t("roleDetails")}</span>
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              {t("assignee")}
            </th>
            <th scope="col" colSpan={onRevoke ? 4 : 3} className="px-4 py-3 font-medium">
              {t("roles")}
            </th>
          </tr>
        </thead>
        {assignees.map((assignee) => (
          <AssigneeRows
            key={assignee.id}
            assignee={assignee}
            rowRef={getRowRef(String(assignee.id))}
            onRevoke={onRevoke}
          />
        ))}
      </table>
    </div>
  );
}
