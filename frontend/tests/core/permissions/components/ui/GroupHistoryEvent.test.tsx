import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";
import type { AuditHistoryEvent } from "@/core/audit/types";

import { GroupHistoryEvent } from "@/core/permissions/components/ui/GroupHistoryEvent";

function event(fields: Partial<AuditHistoryEvent> = {}): AuditHistoryEvent {
  return {
    id: 1,
    category: "group",
    action: "created",
    occurred_at: "2026-12-01T09:30:00Z",
    outcome: "success",
    source: "rest",
    actor_type: "user",
    actor_id: "1",
    actor_label: "Alice",
    target_type: "group",
    target_id: "5",
    target_label: "Reviewers",
    old_values: null,
    new_values: null,
    ...fields,
  };
}

function renderEvent(fields: Partial<AuditHistoryEvent> = {}) {
  return renderWithIntl(
    <ol>
      <GroupHistoryEvent event={event(fields)} />
    </ol>,
  );
}

const COURSE_EDITOR = { role_id: 3, role: "course_editor", scope: "global", scope_object_id: null };

describe("GroupHistoryEvent", () => {
  it("says who did what, with the actor in bold, then when", () => {
    renderEvent();

    const item = screen.getByRole("listitem");
    expect(item).toHaveTextContent("Alice created the group");
    expect(screen.getByText("Alice").tagName).toBe("STRONG");
    expect(item.querySelector("time")).toHaveAttribute("dateTime", "2026-12-01T09:30:00Z");
  });

  it.each([
    [
      "a rename, with the old and new name",
      { action: "updated", old_values: { name: "Graders" }, new_values: { name: "Markers" } },
      "Alice renamed the group from “Graders” to “Markers”",
    ],
    [
      "a new description",
      {
        action: "updated",
        old_values: { name: "Markers", description: "" },
        new_values: { name: "Markers", description: "Marks essays." },
      },
      "Alice changed the group's description",
    ],
    [
      "a rename with a new description",
      {
        action: "updated",
        old_values: { name: "Graders", description: "" },
        new_values: { name: "Markers", description: "Marks essays." },
      },
      "Alice renamed the group from “Graders” to “Markers” and changed its description",
    ],
    ["an update it cannot read", { action: "updated" }, "Alice updated the group"],
    [
      "a member added, without naming them",
      { action: "member_added", new_values: { user_id: 9 } },
      "Alice added a member",
    ],
    [
      "a member removed",
      { action: "member_removed", old_values: { user_id: 9 } },
      "Alice removed a member",
    ],
    [
      "a role assigned, by its name",
      { action: "role_assigned", new_values: COURSE_EDITOR },
      "Alice assigned the “Course editor” role to the group",
    ],
    [
      "a role revoked, by its name",
      { action: "role_revoked", old_values: COURSE_EDITOR },
      "Alice revoked the “Course editor” role from the group",
    ],
    ["a role event without the role", { action: "role_assigned" }, "Alice made another change"],
    ["any other event", { action: "archived" }, "Alice made another change"],
  ])("describes %s", (_case, fields, text) => {
    renderEvent(fields);

    expect(screen.getByRole("listitem")).toHaveTextContent(text);
  });

  it("names a person without a label by their id", () => {
    renderEvent({ actor_label: null, actor_id: "42" });

    expect(screen.getByRole("listitem")).toHaveTextContent("person #42 created the group");
  });
});
