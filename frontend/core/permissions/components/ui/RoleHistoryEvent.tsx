"use client";

import type { Ref } from "react";
import { useFormatter, useTranslations } from "next-intl";
import type { AuditHistoryEvent } from "@/core/audit/types";
import { ROLE_HISTORY_EVENTS } from "@/core/permissions/constants";
import type { PermissionResponse, RoleHistoryMessage } from "@/core/permissions/types";

/** The catalog key of `event`'s message, and the values it fills in. */
function getEventMessage(
  event: AuditHistoryEvent,
  permissions: PermissionResponse[],
): { key: RoleHistoryMessage; values?: Record<string, string> } {
  const eventName = `${event.category}.${event.action}`;
  const message: RoleHistoryMessage = Object.hasOwn(ROLE_HISTORY_EVENTS, eventName)
    ? ROLE_HISTORY_EVENTS[eventName as keyof typeof ROLE_HISTORY_EVENTS]
    : "other";
  switch (message) {
    case "updated": {
      const { old_values: before, new_values: after } = event;
      if (!before || !after) return { key: message };
      const from = before.name;
      const to = after.name;
      const names =
        typeof from === "string" && typeof to === "string" && from !== to ? { from, to } : null;
      const described = before.description !== after.description;
      if (names) return { key: described ? "renamedAndDescribed" : "renamed", values: names };
      return { key: described ? "described" : message };
    }
    case "permissionGranted":
    case "permissionRevoked": {
      const permission = (event.new_values ?? event.old_values)?.permission;
      if (typeof permission !== "string") return { key: "other" };
      const label = permissions.find(({ name }) => name === permission)?.label ?? permission;
      return { key: message, values: { permission: label } };
    }
    default:
      return { key: message };
  }
}

/**
 * One event on a role's history timeline: who did what, with what changed, then when. A permission
 * is named by its label in `permissions`, or by its name when it is no longer declared.
 */
export function RoleHistoryEvent({
  ref,
  event,
  permissions,
}: {
  ref?: Ref<HTMLLIElement>;
  event: AuditHistoryEvent;
  permissions: PermissionResponse[];
}) {
  const t = useTranslations("permissions.roles.detail.history");
  const format = useFormatter();
  const actor =
    event.actor_label ??
    (event.actor_type === "user" && event.actor_id
      ? t("unknownPerson", { id: event.actor_id })
      : (event.actor_id ?? event.actor_type));

  // Who the role was assigned to or revoked from, for the two messages that name them.
  const assignee =
    event.target_label ??
    (event.target_type === "user"
      ? t("unknownPerson", { id: event.target_id ?? "" })
      : t("deletedGroup"));

  const message = getEventMessage(event, permissions);

  return (
    <li ref={ref} tabIndex={-1} className="group/event relative pb-5 pl-6 last:pb-0">
      <span
        aria-hidden="true"
        className="absolute -bottom-[5px] left-1 top-[15px] w-0.5 bg-border group-last/event:hidden"
      />
      <span
        aria-hidden="true"
        className="absolute left-0 top-[5px] h-2.5 w-2.5 rounded-full bg-primary-500"
      />
      <p className="text-sm text-foreground">
        {t.rich(`events.${message.key}`, {
          ...message.values,
          actor,
          name: assignee,
          strong: (chunks) => <strong className="font-semibold">{chunks}</strong>,
        })}
      </p>
      <time dateTime={event.occurred_at} className="mt-0.5 block text-xs text-muted-foreground">
        {format.dateTime(new Date(event.occurred_at), { dateStyle: "medium", timeStyle: "short" })}
      </time>
    </li>
  );
}
