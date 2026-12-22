import type { useTranslations } from "next-intl";
import type { AuditHistoryEvent } from "@/core/audit/types";
import type { HistoryUpdateMessage } from "@/core/permissions/types";

/**
 * The catalog key of `event`'s message, looked up by its category and action in `messages`, or
 * `other` for an event it doesn't list.
 */
export function getHistoryMessageKey<Key extends string>(
  event: AuditHistoryEvent,
  messages: Readonly<Record<string, Key>>,
): Key | "other" {
  const eventName = `${event.category}.${event.action}`;
  return Object.hasOwn(messages, eventName) ? messages[eventName] : "other";
}

/** How an update to a name or description reads: what changed, or just that it was updated. */
export function getUpdateMessage(event: AuditHistoryEvent): HistoryUpdateMessage {
  const { old_values: before, new_values: after } = event;
  if (!before || !after) return { key: "updated" };
  const from = before.name;
  const to = after.name;
  const names =
    typeof from === "string" && typeof to === "string" && from !== to ? { from, to } : null;
  const described = before.description !== after.description;
  if (names) return { key: described ? "renamedAndDescribed" : "renamed", values: names };
  return { key: described ? "described" : "updated" };
}

/** Who did `event`: their name, the person's id when they have none, or else the kind of actor. */
export function getActorName(
  event: AuditHistoryEvent,
  t: ReturnType<typeof useTranslations<"permissions.history">>,
): string {
  return (
    event.actor_label ??
    (event.actor_type === "user" && event.actor_id
      ? t("unknownPerson", { id: event.actor_id })
      : (event.actor_id ?? event.actor_type))
  );
}
