import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { ApiRequestError } from "@/lib/api";
import type { RoleAssignmentListResponse, RoleAssignmentResponse } from "@/core/permissions/types";

const SIGNED_IN_USER_ID = vi.hoisted(() => 900);
vi.mock("@/core/auth/hooks", () => ({
  useAuth: () => ({ token: "test-token", user: { id: SIGNED_IN_USER_ID } }),
}));
const client = vi.hoisted(() => ({
  listRoleAssignments: vi.fn(),
  listRoles: vi.fn(),
  revokeGroupRoleAssignment: vi.fn(),
  revokeUserRoleAssignment: vi.fn(),
}));
vi.mock("@/core/permissions/client", () => client);
const checkPermissions = vi.hoisted(() => vi.fn());
vi.mock("@/lib/permissions/client", () => ({ checkPermissions }));
const { listRoleAssignments, listRoles, revokeGroupRoleAssignment, revokeUserRoleAssignment } =
  client;

import PeoplePage from "@/app/dashboard/permissions/(tabs)/people/PeoplePage";
import { ASSIGNMENTS_PAGE_SIZE } from "@/core/permissions/constants";

const SARA_AS_ADMIN: RoleAssignmentResponse = {
  id: 1,
  assignee_type: "user",
  assignee_id: 17,
  assignee_name: "Sara Ahmed",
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
    checkPermissions.mockReset().mockResolvedValue([false]);
    revokeGroupRoleAssignment.mockReset().mockResolvedValue(undefined);
    revokeUserRoleAssignment.mockReset().mockResolvedValue(undefined);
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

  describe("revoking an assignment", () => {
    const OMAR_AS_ADMIN: RoleAssignmentResponse = {
      ...SARA_AS_ADMIN,
      id: 2,
      assignee_id: 18,
      assignee_name: "Omar Farooq",
    };

    /** Shows the page to a viewer who may revoke roles, listing `assignments`. */
    async function renderForRevoking(assignments: RoleAssignmentResponse[]) {
      checkPermissions.mockResolvedValue([true]);
      listRoleAssignments.mockResolvedValue({ assignments, total: assignments.length });
      renderWithIntl(<PeoplePage />);
      await screen.findByRole("columnheader", { name: "Actions" });
    }

    /** Asks to revoke `label` and confirms in the dialog. */
    async function revokeAndConfirm(label: string) {
      await userEvent.click(screen.getByRole("button", { name: label }));
      await userEvent.click(
        within(screen.getByRole("dialog")).getByRole("button", { name: "Revoke" }),
      );
    }

    it("does not offer to revoke to a viewer who may not revoke roles", async () => {
      listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
      renderWithIntl(<PeoplePage />);
      await screen.findByRole("table", { name: "Who has access" });

      await waitFor(() =>
        expect(checkPermissions).toHaveBeenCalledWith("test-token", [
          { permission: "role.revoke", scope: "role" },
        ]),
      );
      expect(screen.queryByRole("columnheader", { name: "Actions" })).not.toBeInTheDocument();
    });

    it("revokes a person's role after asking, and moves focus to the next row", async () => {
      await renderForRevoking([SARA_AS_ADMIN, OMAR_AS_ADMIN]);

      await userEvent.click(screen.getByRole("button", { name: "Revoke Admin from Sara Ahmed" }));
      const dialog = screen.getByRole("dialog");
      expect(dialog).toHaveTextContent("Revoke Admin from Sara Ahmed?");
      expect(dialog).toHaveTextContent(
        "Sara Ahmed will no longer have this role at: Whole platform. This takes effect right away.",
      );
      expect(revokeUserRoleAssignment).not.toHaveBeenCalled();
      await userEvent.click(within(dialog).getByRole("button", { name: "Revoke" }));

      await waitFor(() =>
        expect(screen.queryByRole("row", { name: /Sara Ahmed/ })).not.toBeInTheDocument(),
      );
      expect(revokeUserRoleAssignment).toHaveBeenCalledWith("test-token", 2, 1);
      expect(screen.getByText("Showing 1 of 1")).toBeInTheDocument();
      expect(screen.getByRole("row", { name: /Omar Farooq/ })).toHaveFocus();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    it("revokes a group's role with the group call, naming the place it applied", async () => {
      await renderForRevoking([
        {
          ...SARA_AS_ADMIN,
          assignee_type: "group",
          assignee_id: 3,
          assignee_name: "CS staff",
          role_id: 5,
          role_name: "course_author",
          scope: "plugin",
          scope_object_id: "openedx",
        },
      ]);

      await userEvent.click(
        screen.getByRole("button", { name: "Revoke Course author from CS staff" }),
      );
      expect(screen.getByRole("dialog")).toHaveTextContent(
        "Everyone in CS staff will no longer have this role through the group at: Plugin · openedx.",
      );
      await userEvent.click(
        within(screen.getByRole("dialog")).getByRole("button", { name: "Revoke" }),
      );

      await waitFor(() =>
        expect(revokeGroupRoleAssignment).toHaveBeenCalledWith("test-token", 5, 1),
      );
      expect(revokeUserRoleAssignment).not.toHaveBeenCalled();
    });

    it("treats an assignment someone else already revoked as revoked", async () => {
      await renderForRevoking([SARA_AS_ADMIN, OMAR_AS_ADMIN]);
      revokeUserRoleAssignment.mockRejectedValue(
        new ApiRequestError({ message: "Not found", fieldErrors: {} }, 404),
      );

      await revokeAndConfirm("Revoke Admin from Sara Ahmed");

      await waitFor(() =>
        expect(screen.queryByRole("row", { name: /Sara Ahmed/ })).not.toBeInTheDocument(),
      );
    });

    it("keeps the row and says so when revoking fails", async () => {
      await renderForRevoking([SARA_AS_ADMIN]);
      revokeUserRoleAssignment.mockRejectedValue(new Error("boom"));

      await revokeAndConfirm("Revoke Admin from Sara Ahmed");

      expect(await within(screen.getByRole("dialog")).findByRole("alert")).toHaveTextContent(
        "Couldn't revoke the role. Try again.",
      );
      // The open dialog hides the page behind it from assistive technology.
      expect(screen.getByRole("row", { name: /Sara Ahmed/, hidden: true })).toBeInTheDocument();
      expect(screen.getByText("Showing 1 of 1")).toBeInTheDocument();
    });

    it("moves focus to the row left when the rows around it are revoked in turn", async () => {
      const hinaAsAdmin = { ...SARA_AS_ADMIN, id: 3, assignee_id: 19, assignee_name: "Hina Malik" };
      await renderForRevoking([SARA_AS_ADMIN, OMAR_AS_ADMIN, hinaAsAdmin]);

      await revokeAndConfirm("Revoke Admin from Sara Ahmed");
      await waitFor(() => expect(screen.getByRole("row", { name: /Omar Farooq/ })).toHaveFocus());
      await userEvent.tab();
      await revokeAndConfirm("Revoke Admin from Hina Malik");

      await waitFor(() =>
        expect(screen.queryByRole("row", { name: /Hina Malik/ })).not.toBeInTheDocument(),
      );
      expect(screen.getByRole("row", { name: /Omar Farooq/ })).toHaveFocus();
    });

    it("moves focus to the empty message when the only row is revoked", async () => {
      await renderForRevoking([SARA_AS_ADMIN]);

      await revokeAndConfirm("Revoke Admin from Sara Ahmed");

      expect(await screen.findByText("No roles have been given to anyone yet.")).toHaveFocus();
    });

    it("still offers the rows not loaded yet when every row shown is revoked", async () => {
      checkPermissions.mockResolvedValue([true]);
      listRoleAssignments.mockResolvedValue({
        assignments: makeAssignments(ASSIGNMENTS_PAGE_SIZE + 1, 1),
        total: ASSIGNMENTS_PAGE_SIZE + 1,
      });
      renderWithIntl(<PeoplePage />);
      await screen.findByRole("columnheader", { name: "Actions" });

      for (let id = 1; id <= ASSIGNMENTS_PAGE_SIZE; id++) {
        fireEvent.click(screen.getByRole("button", { name: `Revoke Admin from Person ${id}` }));
        fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Revoke" }));
        await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      }

      expect(screen.getByRole("button", { name: "Show more" })).toBeInTheDocument();
      expect(screen.queryByText("No roles have been given to anyone yet.")).not.toBeInTheDocument();
    }, 30_000);

    it("shows the server's reason when it refuses to revoke", async () => {
      await renderForRevoking([SARA_AS_ADMIN]);
      revokeUserRoleAssignment.mockRejectedValue(
        new ApiRequestError({ message: "Permission denied", fieldErrors: {} }, 403),
      );

      await revokeAndConfirm("Revoke Admin from Sara Ahmed");

      expect(await within(screen.getByRole("dialog")).findByRole("alert")).toHaveTextContent(
        "Permission denied",
      );
    });

    it("warns before revoking the viewer's own role", async () => {
      await renderForRevoking([
        { ...SARA_AS_ADMIN, assignee_id: SIGNED_IN_USER_ID },
        OMAR_AS_ADMIN,
      ]);

      await userEvent.click(screen.getByRole("button", { name: "Revoke Admin from Sara Ahmed" }));
      expect(screen.getByRole("dialog")).toHaveTextContent("This is your own access.");
      await userEvent.click(
        within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke Admin from Omar Farooq" }));

      expect(screen.getByRole("dialog")).not.toHaveTextContent("This is your own access.");
    });
  });

  it("says so when the assignments cannot be loaded", async () => {
    listRoleAssignments.mockRejectedValue(new Error("boom"));
    renderWithIntl(<PeoplePage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load who has access. Try again later.",
    );
  });
});
