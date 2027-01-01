import type { AuditHistoryEvent } from "@/core/audit/types";

/**
 * Creates an event of an audit history: something Alice created.
 *
 * @param fields The fields that replace the event's own.
 * @returns The event, with `fields` in place of its own.
 */
export function historyEvent(fields: Partial<AuditHistoryEvent> = {}): AuditHistoryEvent {
  return {
    id: 1,
    category: "role",
    action: "created",
    occurred_at: "2026-12-01T09:30:00Z",
    outcome: "success",
    source: "rest",
    actor_type: "user",
    actor_id: "1",
    actor_label: "Alice",
    target_type: null,
    target_id: null,
    target_label: null,
    old_values: null,
    new_values: null,
    ...fields,
  };
}
