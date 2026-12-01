"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { Badge } from "@/core/permissions/components/ui/Badge";
import { getRolePath } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { RoleAssignmentResponse } from "@/core/permissions/types";

/**
 * A table of role assignments, one row per assignment. Focus moves to the `focusedRow`, when
 * given and whenever it changes.
 */
export function RoleAssignmentTable({
  rows,
  focusedRow = null,
}: {
  rows: RoleAssignmentResponse[];
  focusedRow?: RoleAssignmentResponse | null;
}) {
  const t = useTranslations("permissions.people");
  const format = useFormatter();
  const focusedRowElement = useRef<HTMLTableRowElement>(null);

  useEffect(() => {
    focusedRowElement.current?.focus();
  }, [focusedRow]);

  // The scope kind as people read it; a kind without a name here, such as a plugin's own, is shown as it is.
  const getScopeLabel = (scope: string): string => {
    switch (scope) {
      case "global":
        return t("scopes.global");
      case "plugin":
        return t("scopes.plugin");
      case "group":
        return t("scopes.group");
      case "user":
        return t("scopes.user");
      case "role":
        return t("scopes.role");
      case "whitelist":
        return t("scopes.whitelist");
      default:
        return scope;
    }
  };

  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">{t("caption")}</caption>
        <thead className="bg-surface-variant text-muted-foreground">
          <tr>
            <th scope="col" className="px-4 py-3 font-medium">
              {t("assignee")}
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              {t("role")}
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              {t("where")}
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              {t("how")}
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              {t("since")}
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={`${row.assignee_type}-${row.id}`}
              ref={row === focusedRow ? focusedRowElement : undefined}
              tabIndex={-1}
              className="border-t border-border"
            >
              <th scope="row" className="px-4 py-3 font-normal">
                <p className="font-semibold text-foreground">{row.assignee_name}</p>
                {row.assignee_type === "group" && (
                  <p className="text-xs text-muted-foreground">{t("group")}</p>
                )}
              </th>
              <td className="px-4 py-3">
                <Link
                  href={getRolePath(row.role_id)}
                  className="font-medium text-foreground hover:underline"
                >
                  {formatRoleName(row.role_name)}
                </Link>
              </td>
              <td className="px-4 py-3">
                <p className="font-medium text-foreground">{getScopeLabel(row.scope)}</p>
                <code className="text-xs text-muted-foreground">
                  {row.scope_object_id === null ? row.scope : `${row.scope}:${row.scope_object_id}`}
                </code>
              </td>
              <td className="px-4 py-3">
                {row.source === "system" ? (
                  <Badge className="bg-secondary-50 text-secondary-700 dark:bg-secondary-900/30 dark:text-secondary-300">
                    {t("sources.system")}
                  </Badge>
                ) : (
                  <Badge className="bg-neutral-200 text-neutral-700 dark:bg-neutral-700 dark:text-neutral-100">
                    {t("sources.user")}
                  </Badge>
                )}
              </td>
              <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">
                {format.dateTime(new Date(row.assigned_at), { dateStyle: "medium" })}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
