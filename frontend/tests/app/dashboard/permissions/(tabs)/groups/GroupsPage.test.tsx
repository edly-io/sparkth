import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, within } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";
import type { GroupResponse } from "@/core/permissions/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const listGroups = vi.hoisted(() => vi.fn());
vi.mock("@/core/permissions/client", () => ({ listGroups }));
const nav = vi.hoisted(() => ({ query: "" }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(nav.query) }));

import GroupsPage from "@/app/dashboard/permissions/(tabs)/groups/GroupsPage";

const editors: GroupResponse = {
  id: 3,
  name: "Editors",
  description: null,
  member_count: 4,
  role_count: 1,
};
const reviewers: GroupResponse = {
  id: 5,
  name: "Reviewers",
  description: "Check courses before release.",
  member_count: 2,
  role_count: 0,
};

beforeEach(() => {
  vi.clearAllMocks();
  nav.query = "";
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("GroupsPage", () => {
  it("lists the groups the caller may read, with their counts", async () => {
    listGroups.mockResolvedValue([editors]);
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

  it("opens the group named in the address beside the list", async () => {
    nav.query = "group=5";
    listGroups.mockResolvedValue([editors, reviewers]);
    renderWithIntl(<GroupsPage />);

    expect(await screen.findByRole("heading", { name: "Reviewers" })).toBeInTheDocument();
    expect(screen.getByText("Check courses before release.")).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "Groups" });
    expect(within(list).getByRole("link", { name: /Reviewers/ })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("says so, and lists every group, when the group in the address isn't there", async () => {
    nav.query = "group=99";
    listGroups.mockResolvedValue([editors, reviewers]);
    renderWithIntl(<GroupsPage />);

    expect(
      await screen.findByText("That group doesn't exist or you can't see it."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
    expect(screen.getByText("Check courses before release.")).toBeInTheDocument();
  });

  it("lists every group when the address names no valid group", async () => {
    nav.query = "group=abc";
    listGroups.mockResolvedValue([editors, reviewers]);
    renderWithIntl(<GroupsPage />);

    expect(await screen.findByText("Check courses before release.")).toBeInTheDocument();
    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
