"use client";

import type { Ref } from "react";
import { useFormatter, useTranslations } from "next-intl";
import type { AuditHistoryEntry } from "@/core/audit/types";
import { ROLE_HISTORY_EVENTS } from "@/core/permissions/constants";
import type {
  PermissionResponse,
  RoleHistoryEvent,
  RoleHistoryMessage,
} from "@/core/permissions/types";

/** The catalog key of `entry`'s event, or null for an event the history has no name for. */
function getRoleHistoryEventOrNull({
  category,
  action,
}: AuditHistoryEntry): RoleHistoryEvent | null {
  const key = `${category}.${action}`;
  return Object.hasOwn(ROLE_HISTORY_EVENTS, key)
    ? ROLE_HISTORY_EVENTS[key as keyof typeof ROLE_HISTORY_EVENTS]
    : null;
}

/** The catalog key of `entry`'s message, and the values it fills in. */
function getEventMessage(
  entry: AuditHistoryEntry,
  permissions: PermissionResponse[],
  t: ReturnType<typeof useTranslations<"permissions.roles.detail.history">>,
): { key: RoleHistoryMessage; values?: Record<string, string> } {
  const event = getRoleHistoryEventOrNull(entry);
  switch (event) {
    case "updated": {
      const from = String(entry.old_values?.name ?? "");
      const to = String(entry.new_values?.name ?? "");
      return from === to ? { key: "described" } : { key: "renamed", values: { from, to } };
    }
    case "permissionGranted":
    case "permissionRevoked": {
      const name = String((entry.new_values ?? entry.old_values)?.permission);
      const label = permissions.find((permission) => permission.name === name)?.label ?? name;
      return { key: event, values: { permission: label } };
    }
    case "personAssigned":
    case "personRevoked":
    case "groupAssigned":
    case "groupRevoked": {
      const isPerson = entry.target_type === "user";
      const name =
        entry.target_label ??
        (isPerson ? t("unknownPerson", { id: entry.target_id ?? "" }) : t("deletedGroup"));
      return { key: event, values: { name } };
    }
    default:
      return { key: event ?? "other" };
  }
}

/**
 * One event on a role's history timeline: who did what, with what changed, then when. A permission
 * is named by its label in `permissions`, or by its name when it is no longer declared.
 */
export function RoleHistoryEntry({
  ref,
  entry,
  permissions,
}: {
  ref?: Ref<HTMLLIElement>;
  entry: AuditHistoryEntry;
  permissions: PermissionResponse[];
}) {
  const t = useTranslations("permissions.roles.detail.history");
  const format = useFormatter();
  const actor = entry.actor_label ?? entry.actor_id ?? entry.actor_type;

  const message = getEventMessage(entry, permissions, t);

  return (
    <li ref={ref} tabIndex={-1} className="group/entry relative pb-5 pl-6 last:pb-0">
      <span
        aria-hidden="true"
        className="absolute -bottom-[5px] left-1 top-[15px] w-0.5 bg-border group-last/entry:hidden"
      />
      <span
        aria-hidden="true"
        className="absolute left-0 top-[5px] h-2.5 w-2.5 rounded-full bg-primary-500"
      />
      <p className="text-sm text-foreground">
        {t.rich(`events.${message.key}`, {
          ...message.values,
          actor,
          strong: (chunks) => <strong className="font-semibold text-foreground">{chunks}</strong>,
        })}
      </p>
      <time dateTime={entry.occurred_at} className="mt-0.5 block text-xs text-muted-foreground">
        {format.dateTime(new Date(entry.occurred_at), { dateStyle: "medium", timeStyle: "short" })}
      </time>
    </li>
  );
}
