"use client";

import type { Ref } from "react";
import { useTranslations } from "next-intl";
import type { AuditHistoryEvent } from "@/core/audit/types";
import {
  getActorName,
  getUpdateMessage,
  HistoryEvent,
} from "@/core/permissions/components/ui/History";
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
    case "updated":
      return getUpdateMessage(event);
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
  const tHistory = useTranslations("permissions.history");
  // Who the role was assigned to or revoked from, for the two messages that name them.
  const assignee =
    event.target_label ??
    (event.target_type === "user"
      ? tHistory("unknownPerson", { id: event.target_id ?? "" })
      : t("deletedGroup"));
  const message = getEventMessage(event, permissions);

  return (
    <HistoryEvent ref={ref} event={event}>
      {t.rich(`events.${message.key}`, {
        ...message.values,
        actor: getActorName(event, tHistory),
        name: assignee,
        strong: (chunks) => <strong className="font-semibold">{chunks}</strong>,
      })}
    </HistoryEvent>
  );
}
