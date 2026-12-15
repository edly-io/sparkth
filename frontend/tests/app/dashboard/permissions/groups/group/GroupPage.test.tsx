import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, within } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";
import { ApiRequestError } from "@/lib/api";
import { GROUPS_PATH } from "@/core/permissions/paths";
import type { GroupResponse } from "@/core/permissions/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const nav = vi.hoisted(() => ({ query: "id=5" }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(nav.query) }));
const getGroup = vi.hoisted(() => vi.fn());
vi.mock("@/core/permissions/client", () => ({ getGroup }));

import GroupPage from "@/app/dashboard/permissions/groups/group/GroupPage";

const reviewers: GroupResponse = {
  id: 5,
  name: "Reviewers",
  description: "Check courses before release.",
  member_count: 2,
  role_count: 0,
};

beforeEach(() => {
  vi.clearAllMocks();
  nav.query = "id=5";
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("GroupPage", () => {
  it("shows the group named in the address, under a link back to the groups", async () => {
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    expect(await screen.findByRole("heading", { level: 1, name: "Reviewers" })).toBeInTheDocument();
    expect(screen.getByText("Check courses before release.")).toBeInTheDocument();
    expect(getGroup).toHaveBeenCalledWith("test-token", 5);
    const breadcrumb = screen.getByRole("navigation");
    expect(within(breadcrumb).getByRole("link", { name: "Groups" })).toHaveAttribute(
      "href",
      GROUPS_PATH,
    );
  });

  it("says so when there is no such group", async () => {
    getGroup.mockRejectedValue(
      new ApiRequestError({ message: "Group not found: 5", fieldErrors: {} }, 404),
    );
    renderWithIntl(<GroupPage />);

    expect(await screen.findByText("This group doesn't exist.")).toBeInTheDocument();
  });

  it("says so, without asking for a group, when the address names none", async () => {
    nav.query = "id=abc";
    renderWithIntl(<GroupPage />);

    expect(await screen.findByText("This group doesn't exist.")).toBeInTheDocument();
    expect(getGroup).not.toHaveBeenCalled();
  });

  it("says so when loading the group fails", async () => {
    getGroup.mockRejectedValue(new Error("boom"));
    renderWithIntl(<GroupPage />);

    expect(
      await screen.findByText("Couldn't load the group. Try again later."),
    ).toBeInTheDocument();
  });
});
