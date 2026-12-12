import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, within } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";
import type { AuditHistoryEntry } from "@/core/audit/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token", user: null }) }));
const fetchAuditHistory = vi.hoisted(() => vi.fn());
vi.mock("@/core/audit/client", () => ({ fetchAuditHistory }));

import { RoleHistory } from "@/core/permissions/components/ui/RoleHistory";

function entry(id: number, category: string, action: string): AuditHistoryEntry {
  return {
    id,
    category,
    action,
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
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("RoleHistory", () => {
  it("lists the role's history in the order the server sends it, most recent first", async () => {
    fetchAuditHistory.mockResolvedValue({
      items: [
        entry(3, "group", "role_revoked"),
        entry(2, "role", "assigned"),
        entry(1, "role", "created"),
      ],
      next_before_id: null,
    });
    renderWithIntl(<RoleHistory roleId={7} />);

    const rows = within(await screen.findByRole("list", { name: "Role history" })).getAllByRole(
      "listitem",
    );
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("Alice revoked the role from a group");
    expect(rows[1]).toHaveTextContent("Alice assigned the role to a person");
    expect(rows[2]).toHaveTextContent("Alice created the role");
    expect(fetchAuditHistory).toHaveBeenCalledWith("test-token", "role", "7");
  });

  it("says so when nothing has been recorded", async () => {
    fetchAuditHistory.mockResolvedValue({ items: [], next_before_id: null });
    renderWithIntl(<RoleHistory roleId={7} />);

    expect(await screen.findByText("No changes recorded for this role yet.")).toBeInTheDocument();
  });

  it("shows a spinner while the history loads", () => {
    fetchAuditHistory.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<RoleHistory roleId={7} />);

    expect(screen.getByRole("status", { name: "Loading the history…" })).toBeInTheDocument();
  });

  it("says so when the history can't be loaded", async () => {
    fetchAuditHistory.mockRejectedValue(new Error("network down"));
    renderWithIntl(<RoleHistory roleId={7} />);

    expect(
      await screen.findByText("Couldn't load the history. Try again later."),
    ).toBeInTheDocument();
  });
});
