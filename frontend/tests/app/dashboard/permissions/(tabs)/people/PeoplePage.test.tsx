import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import type { RoleAssignmentListResponse, RoleAssignmentResponse } from "@/core/permissions/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const { listRoleAssignments, listRoles } = vi.hoisted(() => ({
  listRoleAssignments: vi.fn(),
  listRoles: vi.fn(),
}));
vi.mock("@/core/permissions/client", () => ({ listRoleAssignments, listRoles }));

import PeoplePage from "@/app/dashboard/permissions/(tabs)/people/PeoplePage";
import { ASSIGNMENTS_PAGE_SIZE } from "@/core/permissions/constants";

const SARA_AS_ADMIN: RoleAssignmentResponse = {
  id: 1,
  assignee_type: "user",
  assignee_id: 17,
  assignee_name: "Sara Ahmed",
  assignee_username: "sara",
  role_id: 2,
  role_name: "admin",
  scope: "global",
  scope_object_id: null,
  source: "user",
  assigned_at: "2026-10-02T09:00:00Z",
};

/** `count` assignments of different people, with ids from `firstId` up. */
function makeAssignments(count: number, firstId: number): RoleAssignmentResponse[] {
  return Array.from({ length: count }, (_, index) => ({
    ...SARA_AS_ADMIN,
    id: firstId + index,
    assignee_name: `Person ${firstId + index}`,
  }));
}

describe("PeoplePage", () => {
  beforeEach(() => {
    listRoleAssignments.mockReset();
    listRoles.mockReset().mockResolvedValue([]);
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("lists the role assignments the caller may see", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    renderWithIntl(<PeoplePage />);

    const table = await screen.findByRole("table", { name: "Who has access" });
    expect(within(table).getByRole("row", { name: /Sara Ahmed/ })).toBeInTheDocument();
    expect(listRoleAssignments).toHaveBeenCalledWith("test-token", {
      limit: ASSIGNMENTS_PAGE_SIZE + 1,
      offset: 0,
    });
    expect(screen.getByText("Showing 1 of 1")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  });

  it("shows the next page when asked, and moves focus to its first row", async () => {
    listRoleAssignments
      .mockResolvedValueOnce({
        assignments: makeAssignments(ASSIGNMENTS_PAGE_SIZE + 1, 1),
        total: 60,
      })
      .mockResolvedValueOnce({
        assignments: makeAssignments(10, ASSIGNMENTS_PAGE_SIZE + 1),
        total: 60,
      });
    renderWithIntl(<PeoplePage />);
    expect(await screen.findByText(`Showing ${ASSIGNMENTS_PAGE_SIZE} of 60`)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Show more" }));

    expect(await screen.findByText("Showing 60 of 60")).toBeInTheDocument();
    expect(listRoleAssignments).toHaveBeenLastCalledWith("test-token", {
      limit: ASSIGNMENTS_PAGE_SIZE + 1,
      offset: ASSIGNMENTS_PAGE_SIZE,
    });
    expect(
      screen.getByRole("row", { name: new RegExp(`Person ${ASSIGNMENTS_PAGE_SIZE + 1}\\b`) }),
    ).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  });

  it("keeps the total when the next page turns out to be empty", async () => {
    listRoleAssignments
      .mockResolvedValueOnce({
        assignments: makeAssignments(ASSIGNMENTS_PAGE_SIZE + 1, 1),
        total: 51,
      })
      .mockResolvedValueOnce({ assignments: [], total: 0 });
    renderWithIntl(<PeoplePage />);

    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));

    expect(await screen.findByText(`Showing ${ASSIGNMENTS_PAGE_SIZE} of 51`)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  });

  it("says so when the next page cannot be loaded, and keeps the rows shown", async () => {
    listRoleAssignments
      .mockResolvedValueOnce({
        assignments: makeAssignments(ASSIGNMENTS_PAGE_SIZE + 1, 1),
        total: 60,
      })
      .mockRejectedValueOnce(new Error("boom"));
    renderWithIntl(<PeoplePage />);

    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load more. Try again.");
    expect(screen.getByText(`Showing ${ASSIGNMENTS_PAGE_SIZE} of 60`)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show more" })).toBeInTheDocument();
  });

  it("shows a spinner while the assignments load", () => {
    listRoleAssignments.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<PeoplePage />);

    expect(screen.getByRole("status", { name: "Loading who has access…" })).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("says so when no role has been given to anyone", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [], total: 0 });
    renderWithIntl(<PeoplePage />);

    expect(await screen.findByText("No roles have been given to anyone yet.")).toBeInTheDocument();
  });

  it("asks once for the assignees whose name contains the trimmed search", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await userEvent.type(
      screen.getByRole("searchbox", { name: "Search people or groups" }),
      " sar ",
    );

    await waitFor(() =>
      expect(listRoleAssignments).toHaveBeenLastCalledWith("test-token", {
        limit: ASSIGNMENTS_PAGE_SIZE + 1,
        offset: 0,
        search: "sar",
      }),
    );
    expect(listRoleAssignments).toHaveBeenCalledTimes(2);
  });

  it("ignores an earlier search that answers after a later one", async () => {
    let answerEarlierSearch!: (page: RoleAssignmentListResponse) => void;
    listRoleAssignments
      .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN], total: 1 })
      .mockReturnValueOnce(new Promise((resolve) => (answerEarlierSearch = resolve)))
      .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN], total: 1 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });
    const searchBox = screen.getByRole("searchbox", { name: "Search people or groups" });

    await userEvent.type(searchBox, "sa");
    await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(2));
    await userEvent.type(searchBox, "r");
    await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(3));
    await screen.findByText("Showing 1 of 1");
    await act(async () =>
      answerEarlierSearch({ assignments: makeAssignments(12, 100), total: 12 }),
    );

    expect(screen.getByText("Showing 1 of 1")).toBeInTheDocument();
  });

  it("says nothing matches when the search finds nothing, and keeps the search box", async () => {
    listRoleAssignments
      .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN], total: 1 })
      .mockResolvedValue({ assignments: [], total: 0 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await userEvent.type(screen.getByRole("searchbox", { name: "Search people or groups" }), "zzz");

    expect(await screen.findByText("No matching assignments found.")).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "Search people or groups" })).toHaveValue("zzz");
    expect(screen.queryByText("No roles have been given to anyone yet.")).not.toBeInTheDocument();
  });

  it("asks for the assignments at the chosen kind of place, together with the search", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });
    await userEvent.type(screen.getByRole("searchbox", { name: "Search people or groups" }), "sar");
    await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(2));

    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: "Where it applies" }),
      "Plugin",
    );
    await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(3));
    expect(listRoleAssignments.mock.lastCall).toEqual([
      "test-token",
      { limit: ASSIGNMENTS_PAGE_SIZE + 1, offset: 0, search: "sar", scope: "plugin" },
    ]);

    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: "Where it applies" }),
      "Anywhere",
    );
    await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(4));
    expect(listRoleAssignments.mock.lastCall).toEqual([
      "test-token",
      { limit: ASSIGNMENTS_PAGE_SIZE + 1, offset: 0, search: "sar" },
    ]);
  });

  it("asks for the assignments of the chosen role", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    listRoles.mockResolvedValue([{ id: 2, name: "admin" }]);
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: "Role" }),
      await screen.findByRole("option", { name: "Admin" }),
    );

    await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(2));
    expect(listRoleAssignments.mock.lastCall).toEqual([
      "test-token",
      { limit: ASSIGNMENTS_PAGE_SIZE + 1, offset: 0, role_id: 2 },
    ]);
    expect(listRoles).toHaveBeenCalledWith("test-token");
  });

  it("offers only All roles when the roles cannot be loaded, and still lists", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    listRoles.mockRejectedValue(new Error("boom"));
    renderWithIntl(<PeoplePage />);

    expect(await screen.findByRole("table", { name: "Who has access" })).toBeInTheDocument();
    await waitFor(() =>
      expect(console.error).toHaveBeenCalledWith(
        "Loading the roles to filter by failed:",
        expect.any(Error),
      ),
    );
    expect(
      within(screen.getByRole("combobox", { name: "Role" }))
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["All roles"]);
  });

  it("says nothing matches when no one holds the chosen role", async () => {
    listRoleAssignments
      .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN], total: 1 })
      .mockResolvedValue({ assignments: [], total: 0 });
    listRoles.mockResolvedValue([{ id: 5, name: "course_author" }]);
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: "Role" }),
      await screen.findByRole("option", { name: "Course author" }),
    );

    expect(await screen.findByText("No matching assignments found.")).toBeInTheDocument();
  });

  it("says nothing matches when no assignment is at the chosen kind of place", async () => {
    listRoleAssignments
      .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN], total: 1 })
      .mockResolvedValue({ assignments: [], total: 0 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: "Where it applies" }),
      "Registration whitelist",
    );

    expect(await screen.findByText("No matching assignments found.")).toBeInTheDocument();
  });

  it("says so when the assignments cannot be loaded", async () => {
    listRoleAssignments.mockRejectedValue(new Error("boom"));
    renderWithIntl(<PeoplePage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load who has access. Try again later.",
    );
  });
});
