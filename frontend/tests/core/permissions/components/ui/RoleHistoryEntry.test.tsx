import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";
import type { AuditHistoryEntry } from "@/core/audit/types";

import { RoleHistoryEntry } from "@/core/permissions/components/ui/RoleHistoryEntry";

function entry(fields: Partial<AuditHistoryEntry> = {}): AuditHistoryEntry {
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
    old_values: null,
    new_values: null,
    ...fields,
  };
}

function renderEntry(fields: Partial<AuditHistoryEntry> = {}) {
  return renderWithIntl(
    <ol>
      <RoleHistoryEntry entry={entry(fields)} />
    </ol>,
  );
}

describe("RoleHistoryEntry", () => {
  it("says who did what, with the actor in bold, then when", () => {
    renderEntry();

    const item = screen.getByRole("listitem");
    expect(item).toHaveTextContent("Alice created the role");
    expect(screen.getByText("Alice").tagName).toBe("STRONG");
    expect(item).toHaveTextContent("Dec 1, 2026");
  });

  it.each([
    ["role", "updated", "renamed the role or changed its description"],
    ["role", "deleted", "deleted the role"],
    ["role", "permission_granted", "granted a permission"],
    ["role", "permission_revoked", "revoked a permission"],
    ["role", "assigned", "assigned the role to a person"],
    ["role", "unassigned", "revoked the role from a person"],
    ["group", "role_assigned", "assigned the role to a group"],
    ["group", "role_revoked", "revoked the role from a group"],
    ["plugin", "configured", "made another change"],
  ])("describes %s.%s as %j", (category, action, sentence) => {
    renderEntry({ category, action });

    expect(screen.getByRole("listitem")).toHaveTextContent(`Alice ${sentence}`);
  });

  it("names an actor without a label by their id", () => {
    renderEntry({ actor_label: null, actor_id: "42" });
    expect(screen.getByRole("listitem")).toHaveTextContent("42 created the role");
  });
});
