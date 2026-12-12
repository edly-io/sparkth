import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import en from "@/core/i18n/catalogs/en";
import { renderWithIntl } from "@/tests/intl";
import type { AuditHistoryEntry, AuditHistoryPage } from "@/core/audit/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token", user: null }) }));
const fetchAuditHistory = vi.hoisted(() => vi.fn());
vi.mock("@/core/audit/client", () => ({ fetchAuditHistory }));
vi.mock("@/core/plugins/context", () => ({ usePluginContext: () => ({ plugins: [] }) }));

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
    target_label: null,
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
        entry(3, "role", "deleted"),
        entry(2, "role", "updated"),
        entry(1, "role", "created"),
      ],
      next_before_id: null,
    });
    renderWithIntl(<RoleHistory roleId={7} permissions={[]} />);

    const rows = within(await screen.findByRole("list", { name: "Role history" })).getAllByRole(
      "listitem",
    );
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("Alice deleted the role");
    expect(rows[1]).toHaveTextContent("Alice changed the role's description");
    expect(rows[2]).toHaveTextContent("Alice created the role");
    expect(fetchAuditHistory).toHaveBeenCalledWith("test-token", "role", "7");
  });

  it("says so when nothing has been recorded", async () => {
    fetchAuditHistory.mockResolvedValue({ items: [], next_before_id: null });
    renderWithIntl(<RoleHistory roleId={7} permissions={[]} />);

    expect(await screen.findByText("No changes recorded for this role yet.")).toBeInTheDocument();
  });

  it("shows a spinner while the history loads", () => {
    fetchAuditHistory.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<RoleHistory roleId={7} permissions={[]} />);

    expect(screen.getByRole("status", { name: "Loading the history…" })).toBeInTheDocument();
  });

  it("says so when the history can't be loaded", async () => {
    fetchAuditHistory.mockRejectedValue(new Error("network down"));
    renderWithIntl(<RoleHistory roleId={7} permissions={[]} />);

    expect(
      await screen.findByText("Couldn't load the history. Try again later."),
    ).toBeInTheDocument();
  });

  it("ignores the history of a role it no longer shows", async () => {
    let answerFirst: (page: AuditHistoryPage) => void = () => {};
    fetchAuditHistory
      .mockReturnValueOnce(new Promise((resolve) => (answerFirst = resolve)))
      .mockResolvedValueOnce({ items: [], next_before_id: null });
    const { rerender } = renderWithIntl(<RoleHistory roleId={7} permissions={[]} />);
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <RoleHistory roleId={8} permissions={[]} />
      </NextIntlClientProvider>,
    );
    expect(await screen.findByText("No changes recorded for this role yet.")).toBeInTheDocument();

    await act(async () =>
      answerFirst({ items: [entry(1, "role", "created")], next_before_id: null }),
    );

    expect(screen.queryByRole("list", { name: "Role history" })).not.toBeInTheDocument();
  });
});
