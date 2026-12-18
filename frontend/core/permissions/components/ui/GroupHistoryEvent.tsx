"use client";

import { useTranslations } from "next-intl";
import type { AuditHistoryEvent } from "@/core/audit/types";
import { GROUP_HISTORY_EVENTS } from "@/core/permissions/constants";
import { getActorName, getUpdateMessage } from "@/core/permissions/historyMessages";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { GroupHistoryMessage } from "@/core/permissions/types";

/** The catalog key of `event`'s message, and the values it fills in. */
function getEventMessage(event: AuditHistoryEvent): {
  key: GroupHistoryMessage;
  values?: Record<string, string>;
} {
  const eventName = `${event.category}.${event.action}`;
  const message: GroupHistoryMessage = Object.hasOwn(GROUP_HISTORY_EVENTS, eventName)
    ? GROUP_HISTORY_EVENTS[eventName as keyof typeof GROUP_HISTORY_EVENTS]
    : "other";
  switch (message) {
    case "updated":
      return getUpdateMessage(event);
    case "roleAssigned":
    case "roleRevoked": {
      const role = (event.new_values ?? event.old_values)?.role;
      if (typeof role !== "string") return { key: "other" };
      return { key: message, values: { role: formatRoleName(role) } };
    }
    default:
      return { key: message };
  }
}

/** What one event on a group's history says: who did what. Members are not named. */
export function GroupHistoryEvent({ event }: { event: AuditHistoryEvent }) {
  const t = useTranslations("permissions.groups.detail.history");
  const tHistory = useTranslations("permissions.history");
  const message = getEventMessage(event);

  return t.rich(`events.${message.key}`, {
    ...message.values,
    actor: getActorName(event, tHistory),
    strong: (chunks) => <strong className="font-semibold">{chunks}</strong>,
  });
}
