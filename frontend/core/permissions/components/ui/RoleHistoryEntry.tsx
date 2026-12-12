"use client";

import type { ReactNode } from "react";
import { useFormatter, useTranslations } from "next-intl";
import type { AuditHistoryEntry } from "@/core/audit/types";

/** The catalog key of each event a role's history can hold, by the event's category and action. */
const ROLE_HISTORY_EVENTS = {
  "role.created": "created",
  "role.updated": "updated",
  "role.deleted": "deleted",
  "role.permission_granted": "permissionGranted",
  "role.permission_revoked": "permissionRevoked",
  "role.assigned": "assigned",
  "role.unassigned": "revoked",
  "group.role_assigned": "groupAssigned",
  "group.role_revoked": "groupRevoked",
} as const;

type RoleHistoryEvent = (typeof ROLE_HISTORY_EVENTS)[keyof typeof ROLE_HISTORY_EVENTS] | "other";

/** The catalog key of `entry`'s event, or "other" for an event without one. */
function getRoleHistoryEvent({ category, action }: AuditHistoryEntry): RoleHistoryEvent {
  return (
    ROLE_HISTORY_EVENTS[`${category}.${action}` as keyof typeof ROLE_HISTORY_EVENTS] ?? "other"
  );
}

/** Shows the actor's name in bold. */
function bold(chunks: ReactNode) {
  return <strong className="font-semibold text-foreground">{chunks}</strong>;
}

/** One event on a role's history timeline: who did what, then when. */
export function RoleHistoryEntry({ entry }: { entry: AuditHistoryEntry }) {
  const t = useTranslations("permissions.roles.detail.history.events");
  const format = useFormatter();

  return (
    <li className="group relative pb-5 pl-6 last:pb-0">
      <span
        aria-hidden="true"
        className="absolute -bottom-[5px] left-1 top-[15px] w-0.5 bg-border group-last:hidden"
      />
      <span
        aria-hidden="true"
        className="absolute left-0 top-[5px] h-2.5 w-2.5 rounded-full bg-primary-500"
      />
      <p className="text-sm text-foreground">
        {t.rich(getRoleHistoryEvent(entry), {
          actor: entry.actor_label ?? entry.actor_id ?? entry.actor_type,
          strong: bold,
        })}
      </p>
      <p className="mt-0.5 text-xs text-muted-foreground">
        {format.dateTime(new Date(entry.occurred_at), { dateStyle: "medium", timeStyle: "short" })}
      </p>
    </li>
  );
}
