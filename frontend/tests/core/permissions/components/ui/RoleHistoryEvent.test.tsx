import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";
import type { AuditHistoryEvent } from "@/core/audit/types";
import type { PermissionResponse } from "@/core/permissions/types";

import { RoleHistoryEvent } from "@/core/permissions/components/ui/RoleHistoryEvent";

const SYNC: PermissionResponse = {
  name: "googledrive.sync",
  label: "Sync Drive folders",
  description: "Fetch new and changed files.",
  category: "Google Drive",
  risks: [],
  requires: [],
  scopes: ["global"],
};

function event(fields: Partial<AuditHistoryEvent> = {}): AuditHistoryEvent {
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
    target_type: "role",
    target_id: "7",
    target_label: null,
    old_values: null,
    new_values: null,
    ...fields,
  };
}

function renderEvent(fields: Partial<AuditHistoryEvent> = {}) {
  return renderWithIntl(
    <ol>
      <RoleHistoryEvent event={event(fields)} permissions={[SYNC]} />
    </ol>,
  );
}

const ASSIGNED_TO_SARA = {
  category: "role",
  action: "assigned",
  target_type: "user",
  target_id: "9",
  target_label: "Sara Ahmed",
  new_values: { role_id: 7, role: "course_author", scope: "plugin", scope_object_id: "openedx" },
};

describe("RoleHistoryEvent", () => {
  it("says who did what, with the actor in bold, then when", () => {
    renderEvent();

    const item = screen.getByRole("listitem");
    expect(item).toHaveTextContent("Alice created the role");
    expect(screen.getByText("Alice").tagName).toBe("STRONG");
    expect(item.querySelector("time")).toHaveAttribute("dateTime", "2026-12-01T09:30:00Z");
    expect(item).toHaveTextContent("Dec 1, 2026");
  });

  it.each([
    [
      "a rename, with the old and new name",
      { action: "updated", old_values: { name: "grader" }, new_values: { name: "marker" } },
      "Alice renamed the role from “grader” to “marker”",
    ],
    [
      "a new description",
      {
        action: "updated",
        old_values: { name: "grader", description: "a" },
        new_values: { name: "grader", description: "b" },
      },
      "Alice changed the role's description",
    ],
    [
      "a rename with a new description",
      {
        action: "updated",
        old_values: { name: "grader", description: "a" },
        new_values: { name: "marker", description: "b" },
      },
      "Alice renamed the role from “grader” to “marker” and changed its description",
    ],
    [
      "a permission granted, by its label",
      { action: "permission_granted", new_values: { permission: "googledrive.sync" } },
      "Alice granted “Sync Drive folders” permission",
    ],
    [
      "a permission revoked that is no longer declared, by its name",
      { action: "permission_revoked", old_values: { permission: "openedx.course.publish" } },
      "Alice revoked “openedx.course.publish” permission",
    ],
    ["the role assigned to a person", ASSIGNED_TO_SARA, "Alice assigned the role to Sara Ahmed"],
    [
      "the role revoked from a person",
      {
        action: "unassigned",
        target_type: "user",
        target_id: "9",
        target_label: "Sara Ahmed",
        old_values: { role_id: 7, scope: "global", scope_object_id: null },
      },
      "Alice revoked the role from Sara Ahmed",
    ],
    [
      "the role assigned to a group",
      {
        category: "group",
        action: "role_assigned",
        target_type: "group",
        target_id: "3",
        target_label: "CS staff",
        new_values: { role_id: 7, scope: "global", scope_object_id: null },
      },
      "Alice assigned the role to CS staff",
    ],
    [
      "the role revoked from a deleted group",
      {
        category: "group",
        action: "role_revoked",
        target_type: "group",
        target_id: "3",
        old_values: { role_id: 7, scope: "global", scope_object_id: null },
      },
      "Alice revoked the role from a deleted group",
    ],
    [
      "the role assigned to a person it has no name for",
      { ...ASSIGNED_TO_SARA, target_label: null },
      "Alice assigned the role to person #9",
    ],
    [
      "a permission change whose snapshot names no permission",
      { action: "permission_granted", new_values: {} },
      "Alice made another change",
    ],
    [
      "an update with no earlier snapshot",
      { action: "updated", old_values: null, new_values: { name: "marker" } },
      "Alice updated the role",
    ],
    [
      "an event it has no sentence for",
      { category: "plugin", action: "configured" },
      "Alice made another change",
    ],
  ])("describes %s", (_case, fields, sentence) => {
    renderEvent(fields);

    expect(screen.getByRole("listitem")).toHaveTextContent(sentence);
  });

  it("shows the person or group in bold", () => {
    renderEvent(ASSIGNED_TO_SARA);

    expect(screen.getByText("Sara Ahmed").tagName).toBe("STRONG");
  });

  it("names a person without a label by their id", () => {
    renderEvent({ actor_label: null, actor_id: "42" });

    expect(screen.getByRole("listitem")).toHaveTextContent("person #42 created the role");
  });

  it("names an actor that is not a person by its type", () => {
    renderEvent({ actor_type: "system", actor_label: null, actor_id: null });

    expect(screen.getByRole("listitem")).toHaveTextContent("system created the role");
  });
});
