"use client";

import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { getRolePath } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { RoleAssignmentResponse } from "@/core/permissions/types";

/** A table of role assignments: who holds which role, where, and since when. */
export function RoleAssignmentTable({ assignments }: { assignments: RoleAssignmentResponse[] }) {
  const t = useTranslations("permissions.people");
  const format = useFormatter();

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
              {t("who")}
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              {t("role")}
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              {t("where")}
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              {t("since")}
            </th>
          </tr>
        </thead>
        <tbody>
          {assignments.map((assignment) => (
            <tr
              key={`${assignment.assignee_type}-${assignment.id}`}
              className="border-t border-border"
            >
              <th scope="row" className="px-4 py-3 font-normal">
                <p className="font-semibold text-foreground">{assignment.assignee_name}</p>
                {assignment.assignee_type === "group" && (
                  <p className="text-xs text-muted-foreground">{t("group")}</p>
                )}
              </th>
              <td className="px-4 py-3">
                <Link
                  href={getRolePath(assignment.role_id)}
                  className="font-medium text-foreground hover:underline"
                >
                  {formatRoleName(assignment.role_name)}
                </Link>
              </td>
              <td className="px-4 py-3">
                <p className="font-medium text-foreground">{getScopeLabel(assignment.scope)}</p>
                <code className="text-xs text-muted-foreground">
                  {assignment.scope_object_id === null
                    ? assignment.scope
                    : `${assignment.scope}:${assignment.scope_object_id}`}
                </code>
              </td>
              <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">
                {format.dateTime(new Date(assignment.assigned_at), { dateStyle: "medium" })}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
