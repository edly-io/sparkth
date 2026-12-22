import { afterEach, describe, it, expect, vi, beforeEach } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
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
  revokeUserRoleAssignment: vi.fn(),
}));
vi.mock("@/core/permissions/client", () => client);
const checkPermissions = vi.hoisted(() => vi.fn());
vi.mock("@/lib/permissions/client", () => ({ checkPermissions }));
const { listRoleAssignments, listRoles, revokeUserRoleAssignment } = client;

import PeoplePage from "@/app/dashboard/permissions/(tabs)/people/PeoplePage";
import { ASSIGNMENTS_PAGE_SIZE } from "@/core/permissions/constants";
import { PLUGIN_PERMISSION_SCOPES } from "@/lib/permissions/slots";

const SARA_AS_ADMIN: RoleAssignmentResponse = {
  id: 1,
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

/** One assignment each for `count` different people, with ids from `firstId` up. */
function makeAssignments(count: number, firstId: number): RoleAssignmentResponse[] {
  return Array.from({ length: count }, (_, index) => ({
    ...SARA_AS_ADMIN,
    id: firstId + index,
    assignee_id: firstId + index,
    assignee_name: `Person ${firstId + index}`,
    assignee_username: `person${firstId + index}`,
  }));
}

/** Adds `text` to the filter bar in one step, so the list loads once for it. */
async function enterFilter(text: string) {
  await userEvent.click(screen.getByRole("combobox", { name: "Filter people" }));
  await userEvent.paste(text);
}

describe("PeoplePage", () => {
  afterEach(() => {
    PLUGIN_PERMISSION_SCOPES.clear();
  });

  beforeEach(() => {
    listRoleAssignments.mockReset();
    listRoles.mockReset().mockResolvedValue([]);
    checkPermissions
      .mockReset()
      .mockImplementation((_token: string, checks: unknown[]) =>
        Promise.resolve(checks.map(() => false)),
      );
    revokeUserRoleAssignment.mockReset().mockResolvedValue(undefined);
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("links to assigning a role to someone who may", async () => {
    checkPermissions.mockImplementation((_token: string, checks: { permission: string }[]) =>
      Promise.resolve(checks.map(({ permission }) => permission !== "role.revoke")),
    );
    listRoleAssignments.mockResolvedValue({ assignments: [], total: 0 });
    renderWithIntl(<PeoplePage />);

    expect(await screen.findByRole("link", { name: "Assign role" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/assign",
    );
  });

  it("offers no Assign role to someone the Assign role page would turn away", async () => {
    checkPermissions.mockImplementation((_token: string, checks: { permission: string }[]) =>
      Promise.resolve(checks.map(({ permission }) => permission !== "user.read")),
    );
    listRoleAssignments.mockResolvedValue({ assignments: [], total: 0 });
    renderWithIntl(<PeoplePage />);

    await waitFor(() => expect(checkPermissions).toHaveBeenCalled());
    expect(screen.queryByRole("link", { name: "Assign role" })).not.toBeInTheDocument();
  });

  it("asks about revoking and assigning roles in one request", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [], total: 0 });
    renderWithIntl(<PeoplePage />);

    await waitFor(() => expect(checkPermissions).toHaveBeenCalled());
    expect(checkPermissions).toHaveBeenCalledTimes(1);
    expect(checkPermissions.mock.calls[0][1]).toEqual(
      expect.arrayContaining([
        { permission: "role.revoke", scope: "role" },
        expect.objectContaining({ permission: "role.assign" }),
      ]),
    );
  });

  it("offers no Assign role to someone who may not assign roles", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [], total: 0 });
    renderWithIntl(<PeoplePage />);

    await waitFor(() => expect(checkPermissions).toHaveBeenCalled());
    expect(screen.queryByRole("link", { name: "Assign role" })).not.toBeInTheDocument();
  });

  it("lists each person once, however many roles they hold", async () => {
    listRoleAssignments.mockResolvedValue({
      assignments: [SARA_AS_ADMIN, { ...SARA_AS_ADMIN, id: 2, role_id: 5, role_name: "editor" }],
      total: 1,
    });
    renderWithIntl(<PeoplePage />);

    const table = await screen.findByRole("table", { name: "Who has access" });
    const sara = within(table).getByRole("row", { name: /Sara Ahmed/ });
    expect(within(sara).getByText("Admin")).toBeInTheDocument();
    expect(within(sara).getByText("Editor")).toBeInTheDocument();
    expect(listRoleAssignments).toHaveBeenCalledWith("test-token", {
      limit: ASSIGNMENTS_PAGE_SIZE + 1,
      offset: 0,
    });
    expect(screen.getByText("Showing 1 of 1")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  });

  it("shows the next page of people when asked, and moves focus to its first row", async () => {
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

  it("asks once for the assignees whose name contains the words typed", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await userEvent.type(screen.getByRole("combobox", { name: "Filter people" }), " sar ");

    await waitFor(() =>
      expect(listRoleAssignments).toHaveBeenLastCalledWith("test-token", {
        limit: ASSIGNMENTS_PAGE_SIZE + 1,
        offset: 0,
        search: "sar",
      }),
    );
    expect(listRoleAssignments).toHaveBeenCalledTimes(2);
  });

  it("ignores an earlier filter that answers after a later one", async () => {
    let answerEarlierFilter!: (page: RoleAssignmentListResponse) => void;
    listRoleAssignments
      .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN], total: 1 })
      .mockReturnValueOnce(new Promise((resolve) => (answerEarlierFilter = resolve)))
      .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN], total: 1 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await enterFilter("sa");
    await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(2));
    await enterFilter("r");
    await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(3));
    await screen.findByText("Showing 1 of 1");
    await act(async () =>
      answerEarlierFilter({ assignments: makeAssignments(12, 100), total: 12 }),
    );

    expect(screen.getByText("Showing 1 of 1")).toBeInTheDocument();
  });

  it("says nothing matches when the filter finds nothing, and keeps the filter", async () => {
    listRoleAssignments
      .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN], total: 1 })
      .mockResolvedValue({ assignments: [], total: 0 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await enterFilter("zzz");

    expect(await screen.findByText("No matching assignments found.")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Filter people" })).toHaveValue("zzz");
    expect(screen.queryByText("No roles have been given to anyone yet.")).not.toBeInTheDocument();
  });

  it("asks for the assignments at the places named, until the filter is cleared", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await enterFilter("sar where:plugin,group");
    await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(2));
    expect(listRoleAssignments.mock.lastCall).toEqual([
      "test-token",
      { limit: ASSIGNMENTS_PAGE_SIZE + 1, offset: 0, search: "sar", scope: ["group", "plugin"] },
    ]);

    await userEvent.click(screen.getByRole("button", { name: "Clear filter" }));
    await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(3));
    expect(listRoleAssignments.mock.lastCall).toEqual([
      "test-token",
      { limit: ASSIGNMENTS_PAGE_SIZE + 1, offset: 0 },
    ]);
  });

  it("asks for the assignments of the roles named", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    listRoles.mockResolvedValue([
      { id: 2, name: "admin" },
      { id: 5, name: "course_author" },
      { id: 8, name: "viewer" },
    ]);
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });
    await waitFor(() => expect(listRoles).toHaveBeenCalledWith("test-token"));

    await enterFilter("role:admin,course_author");

    await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(2));
    expect(listRoleAssignments.mock.lastCall).toEqual([
      "test-token",
      { limit: ASSIGNMENTS_PAGE_SIZE + 1, offset: 0, role_id: [2, 5] },
    ]);
  });

  it("suggests the roles and the places to filter by", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    listRoles.mockResolvedValue([{ id: 5, name: "course_author" }]);
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });
    const filterBar = screen.getByRole("combobox", { name: "Filter people" });

    await userEvent.type(filterBar, "role:");
    expect(
      await screen.findByRole("option", { name: "role:course_authorCourse author" }),
    ).toBeInTheDocument();

    await userEvent.clear(filterBar);
    await userEvent.type(filterBar, "where:");
    expect(screen.getByRole("option", { name: "where:pluginPlugin" })).toBeInTheDocument();
  });

  it("suggests a scope a plugin registered as a place to filter by", async () => {
    PLUGIN_PERMISSION_SCOPES.set("compose", [
      {
        name: "conversation",
        useObjectLabel: () => "Which conversation",
        parent: "user",
        listObjects: vi.fn(),
      },
    ]);
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await userEvent.type(screen.getByRole("combobox", { name: "Filter people" }), "where:");

    expect(
      screen.getByRole("option", { name: "where:conversationConversation" }),
    ).toBeInTheDocument();
  });

  it("still lists when the roles cannot be loaded, and says it cannot filter by role", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    listRoles.mockRejectedValue(new Error("boom"));
    renderWithIntl(<PeoplePage />);

    expect(await screen.findByRole("table", { name: "Who has access" })).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the roles, so the list can't be filtered by role. Try again later.",
    );
    expect(console.error).toHaveBeenCalledWith(
      "Loading the roles to filter by failed:",
      expect.any(Error),
    );

    await enterFilter("role:admin");

    expect(await screen.findByText("No matching assignments found.")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(listRoleAssignments).toHaveBeenCalledTimes(1);
  });

  it("says nothing matches, without asking, when the filter names no role that exists", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await enterFilter("role:nobody");

    expect(await screen.findByText("No matching assignments found.")).toBeInTheDocument();
    expect(screen.getByText("0 people match")).toBeInTheDocument();
    expect(listRoleAssignments).toHaveBeenCalledTimes(1);
  });

  it("says nothing matches when no assignment is at the place named", async () => {
    listRoleAssignments
      .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN], total: 1 })
      .mockResolvedValue({ assignments: [], total: 0 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });

    await enterFilter("where:whitelist");

    expect(await screen.findByText("No matching assignments found.")).toBeInTheDocument();
  });

  it("says how many people match the filter, and nothing without one", async () => {
    listRoleAssignments
      .mockResolvedValueOnce({ assignments: makeAssignments(3, 1), total: 3 })
      .mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    renderWithIntl(<PeoplePage />);
    await screen.findByRole("table", { name: "Who has access" });
    expect(screen.queryByText("3 people match")).not.toBeInTheDocument();

    await enterFilter("sar");

    expect(await screen.findByText("1 person matches")).toBeInTheDocument();
  });

  describe("revoking an assignment", () => {
    const SARA_AS_EDITOR: RoleAssignmentResponse = {
      ...SARA_AS_ADMIN,
      id: 3,
      role_id: 5,
      role_name: "editor",
      scope: "plugin",
      scope_object_id: "openedx",
    };
    const OMAR_AS_ADMIN: RoleAssignmentResponse = {
      ...SARA_AS_ADMIN,
      id: 2,
      assignee_id: 18,
      assignee_name: "Omar Farooq",
      assignee_username: "omar",
    };

    /** Shows the page to a viewer who may revoke roles, listing `assignments`. */
    async function renderForRevoking(assignments: RoleAssignmentResponse[]) {
      checkPermissions.mockResolvedValue([true]);
      listRoleAssignments.mockResolvedValue({
        assignments,
        total: new Set(assignments.map(({ assignee_id }) => assignee_id)).size,
      });
      renderWithIntl(<PeoplePage />);
      await screen.findByRole("table", { name: "Who has access" });
    }

    /** Opens `name`'s row, asks to revoke `role` from them and confirms in the dialog. */
    async function revokeAndConfirm(role: string, name: string) {
      const show = screen.queryByRole("button", { name: `Show the roles of ${name}` });
      if (show) await userEvent.click(show);
      await userEvent.click(
        await screen.findByRole("button", { name: `Revoke ${role} from ${name}` }),
      );
      await userEvent.click(
        within(screen.getByRole("dialog")).getByRole("button", { name: "Revoke" }),
      );
    }

    it("does not offer to revoke to a viewer who may not revoke roles", async () => {
      listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
      renderWithIntl(<PeoplePage />);
      await screen.findByRole("table", { name: "Who has access" });
      await waitFor(() =>
        expect(checkPermissions).toHaveBeenCalledWith(
          "test-token",
          expect.arrayContaining([{ permission: "role.revoke", scope: "role" }]),
        ),
      );

      await userEvent.click(screen.getByRole("button", { name: "Show the roles of Sara Ahmed" }));

      expect(screen.queryByRole("button", { name: /^Revoke/ })).not.toBeInTheDocument();
    });

    it("revokes a role after asking, loads the list again and moves focus to the list", async () => {
      checkPermissions.mockResolvedValue([true]);
      listRoleAssignments
        .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN, SARA_AS_EDITOR], total: 1 })
        .mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
      renderWithIntl(<PeoplePage />);
      await screen.findByRole("table", { name: "Who has access" });
      await userEvent.click(screen.getByRole("button", { name: "Show the roles of Sara Ahmed" }));

      await userEvent.click(screen.getByRole("button", { name: "Revoke Editor from Sara Ahmed" }));
      const dialog = screen.getByRole("dialog");
      expect(dialog).toHaveTextContent("Revoke Editor from Sara Ahmed?");
      expect(dialog).toHaveTextContent(
        "Sara Ahmed will no longer have this role at: Plugin · openedx. This takes effect right away.",
      );
      expect(revokeUserRoleAssignment).not.toHaveBeenCalled();
      await userEvent.click(within(dialog).getByRole("button", { name: "Revoke" }));

      await waitFor(() => expect(screen.queryByText("Editor")).not.toBeInTheDocument());
      expect(revokeUserRoleAssignment).toHaveBeenCalledExactlyOnceWith("test-token", 5, 3);
      expect(listRoleAssignments).toHaveBeenCalledTimes(2);
      expect(listRoleAssignments.mock.lastCall).toEqual([
        "test-token",
        { limit: ASSIGNMENTS_PAGE_SIZE + 1, offset: 0 },
      ]);
      expect(await screen.findByText("Admin")).toBeInTheDocument();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      const table = screen.getByRole("table", { name: "Who has access" });
      expect(table.closest("[tabindex='-1']")).toHaveFocus();
      expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    });

    it("no longer lists a person whose last role was revoked", async () => {
      checkPermissions.mockResolvedValue([true]);
      listRoleAssignments
        .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN, OMAR_AS_ADMIN], total: 2 })
        .mockResolvedValue({ assignments: [OMAR_AS_ADMIN], total: 1 });
      renderWithIntl(<PeoplePage />);
      await screen.findByRole("table", { name: "Who has access" });

      await revokeAndConfirm("Admin", "Sara Ahmed");

      await waitFor(() => expect(screen.queryByText("Sara Ahmed")).not.toBeInTheDocument());
      expect(await screen.findByText("Showing 1 of 1")).toBeInTheDocument();
      expect(screen.getByText("Omar Farooq")).toBeInTheDocument();
    });

    it("offers no Revoke for a role granted by the system or held through a group", async () => {
      await renderForRevoking([
        SARA_AS_ADMIN,
        { ...SARA_AS_EDITOR, id: 7, source: "system" },
        { ...SARA_AS_EDITOR, id: 8, source: "group", group_id: 3, group_name: "CS staff" },
      ]);

      await userEvent.click(screen.getByRole("button", { name: "Show the roles of Sara Ahmed" }));

      expect(
        screen.getAllByRole("button", { name: /^Revoke/ }).map((button) => button.ariaLabel),
      ).toEqual(["Revoke Admin from Sara Ahmed"]);
    });

    it("loads the list again when someone else had already revoked the assignment", async () => {
      await renderForRevoking([SARA_AS_ADMIN, OMAR_AS_ADMIN]);
      revokeUserRoleAssignment.mockRejectedValue(
        new ApiRequestError({ message: "Not found", fieldErrors: {} }, 404),
      );

      await revokeAndConfirm("Admin", "Sara Ahmed");

      await waitFor(() => expect(listRoleAssignments).toHaveBeenCalledTimes(2));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    it("keeps the role and says so when revoking fails", async () => {
      await renderForRevoking([SARA_AS_ADMIN]);
      revokeUserRoleAssignment.mockRejectedValue(new Error("boom"));

      await revokeAndConfirm("Admin", "Sara Ahmed");

      expect(await within(screen.getByRole("dialog")).findByRole("alert")).toHaveTextContent(
        "Couldn't revoke the role. Try again.",
      );
      // The open dialog hides the page behind it from assistive technology.
      expect(
        screen.getByRole("button", { name: "Revoke Admin from Sara Ahmed", hidden: true }),
      ).toBeInTheDocument();
      expect(screen.getByText("Showing 1 of 1")).toBeInTheDocument();
      expect(listRoleAssignments).toHaveBeenCalledTimes(1);
    });

    it("shows the server's reason when it refuses to revoke", async () => {
      await renderForRevoking([SARA_AS_ADMIN]);
      revokeUserRoleAssignment.mockRejectedValue(
        new ApiRequestError({ message: "Permission denied", fieldErrors: {} }, 403),
      );

      await revokeAndConfirm("Admin", "Sara Ahmed");

      expect(await within(screen.getByRole("dialog")).findByRole("alert")).toHaveTextContent(
        "Permission denied",
      );
    });

    it("says no roles have been given once the last one is revoked", async () => {
      checkPermissions.mockResolvedValue([true]);
      listRoleAssignments
        .mockResolvedValueOnce({ assignments: [SARA_AS_ADMIN], total: 1 })
        .mockResolvedValue({ assignments: [], total: 0 });
      renderWithIntl(<PeoplePage />);
      await screen.findByRole("table", { name: "Who has access" });

      await revokeAndConfirm("Admin", "Sara Ahmed");

      expect(
        await screen.findByText("No roles have been given to anyone yet."),
      ).toBeInTheDocument();
    });

    it("warns before revoking the viewer's own role", async () => {
      await renderForRevoking([
        { ...SARA_AS_ADMIN, assignee_id: SIGNED_IN_USER_ID },
        OMAR_AS_ADMIN,
      ]);
      await userEvent.click(screen.getByRole("button", { name: "Show the roles of Sara Ahmed" }));
      await userEvent.click(screen.getByRole("button", { name: "Show the roles of Omar Farooq" }));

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
