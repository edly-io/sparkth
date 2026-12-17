"use client";

import type { Ref } from "react";
import { useTranslations } from "next-intl";
import type { AuditHistoryEvent } from "@/core/audit/types";
import {
  getActorName,
  getUpdateMessage,
  HistoryEvent,
  type UpdateMessage,
} from "@/core/permissions/components/ui/History";
import { formatRoleName } from "@/core/permissions/roleDisplay";

/** The catalog key of `event`'s message, and the values it fills in. */
function getEventMessage(
  event: AuditHistoryEvent,
):
  | UpdateMessage
  | { key: "created" | "memberAdded" | "memberRemoved" | "other" }
  | { key: "roleAssigned" | "roleRevoked"; values: { role: string } } {
  switch (`${event.category}.${event.action}`) {
    case "group.created":
      return { key: "created" };
    case "group.updated":
      return getUpdateMessage(event);
    case "group.member_added":
      return { key: "memberAdded" };
    case "group.member_removed":
      return { key: "memberRemoved" };
    case "group.role_assigned":
    case "group.role_revoked": {
      const role = (event.new_values ?? event.old_values)?.role;
      if (typeof role !== "string") return { key: "other" };
      const key = event.action === "role_assigned" ? "roleAssigned" : "roleRevoked";
      return { key, values: { role: formatRoleName(role) } };
    }
    default:
      return { key: "other" };
  }
}

/** One event on a group's history timeline: who did what, then when. Members are not named. */
export function GroupHistoryEvent({
  ref,
  event,
}: {
  ref?: Ref<HTMLLIElement>;
  event: AuditHistoryEvent;
}) {
  const t = useTranslations("permissions.groups.detail.history");
  const tHistory = useTranslations("permissions.history");
  const message = getEventMessage(event);

  return (
    <HistoryEvent ref={ref} event={event}>
      {t.rich(`events.${message.key}`, {
        ...("values" in message ? message.values : {}),
        actor: getActorName(event, tHistory),
        strong: (chunks) => <strong className="font-semibold">{chunks}</strong>,
      })}
    </HistoryEvent>
  );
}
