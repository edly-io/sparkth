import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, within } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const listGroups = vi.hoisted(() => vi.fn());
vi.mock("@/core/permissions/client", () => ({ listGroups }));

import GroupsPage from "@/app/dashboard/permissions/(tabs)/groups/GroupsPage";

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("GroupsPage", () => {
  it("lists the groups the caller may read, with their counts", async () => {
    listGroups.mockResolvedValue([
      { id: 3, name: "Editors", description: null, member_count: 4, role_count: 1 },
    ]);
    renderWithIntl(<GroupsPage />);

    const list = await screen.findByRole("list", { name: "Groups" });
    expect(within(list).getByRole("listitem")).toHaveTextContent("Editors");
    expect(within(list).getByRole("listitem")).toHaveTextContent("4 members · 1 role");
    expect(listGroups).toHaveBeenCalledWith("test-token");
  });

  it("says so when there are no groups", async () => {
    listGroups.mockResolvedValue([]);
    renderWithIntl(<GroupsPage />);

    expect(await screen.findByText("No groups yet.")).toBeInTheDocument();
  });

  it("says so when loading the groups fails", async () => {
    listGroups.mockRejectedValue(new Error("boom"));
    renderWithIntl(<GroupsPage />);

    expect(
      await screen.findByText("Couldn't load the groups. Try again later."),
    ).toBeInTheDocument();
  });
});
