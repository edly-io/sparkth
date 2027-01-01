import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { historyEvent } from "@/tests/audit";
import { renderWithIntl } from "@/tests/intl";
import type { AuditHistoryEvent } from "@/core/audit/types";

import { GroupHistoryEvent } from "@/core/permissions/components/ui/GroupHistoryEvent";

const GROUP_EVENT = {
  category: "group",
  target_type: "group",
  target_id: "5",
  target_label: "Reviewers",
};

function renderEvent(fields: Partial<AuditHistoryEvent> = {}) {
  return renderWithIntl(<GroupHistoryEvent event={historyEvent({ ...GROUP_EVENT, ...fields })} />);
}

const COURSE_EDITOR = { role_id: 3, role: "course_editor", scope: "global", scope_object_id: null };

describe("GroupHistoryEvent", () => {
  it("says who did what, with the actor in bold", () => {
    renderEvent();

    expect(document.body).toHaveTextContent("Alice created the group");
    expect(screen.getByText("Alice").tagName).toBe("STRONG");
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

    expect(document.body).toHaveTextContent(text);
  });

  it("names a person without a label by their id", () => {
    renderEvent({ actor_label: null, actor_id: "42" });

    expect(document.body).toHaveTextContent("person #42 created the group");
  });
});
