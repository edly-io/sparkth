import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import userEvent from "@testing-library/user-event";
import en from "@/core/i18n/catalogs/en";
import { renderWithIntl } from "@/tests/intl";
import { ApiRequestError } from "@/lib/api";
import type {
  GroupRoleAssignmentResponse,
  UserRoleAssignmentResponse,
} from "@/core/permissions/types";

vi.mock("@/core/auth/hooks", () => ({
  useAuth: () => ({ token: "test-token", user: { id: SIGNED_IN_USER_ID } }),
}));
const SIGNED_IN_USER_ID = vi.hoisted(() => 900);
const client = vi.hoisted(() => ({
  listRoleUserAssignments: vi.fn(),
  listRoleGroupAssignments: vi.fn(),
  revokeUserRoleAssignment: vi.fn(),
  revokeGroupRoleAssignment: vi.fn(),
}));
vi.mock("@/core/permissions/client", () => client);
vi.mock("@/core/plugins/context", () => ({
  usePluginContext: () => ({
    plugins: [{ plugin_name: "openedx", display: { display_name: "Open edX" } }],
  }),
}));
const {
  listRoleUserAssignments,
  listRoleGroupAssignments,
  revokeUserRoleAssignment,
  revokeGroupRoleAssignment,
} = client;

import { ASSIGNEES_PAGE_SIZE, RoleAssignees } from "@/core/permissions/components/ui/RoleAssignees";

function userAssignment(
  id: number,
  fields: Partial<UserRoleAssignmentResponse> = {},
): UserRoleAssignmentResponse {
  return {
    id,
    user_id: id,
    name: `Person ${id}`,
    username: `person${id}`,
    role_id: 7,
    role_name: "grader",
    scope: "global",
    scope_object_id: null,
    assigned_at: "2026-10-20T09:00:00Z",
    ...fields,
  };
}

function groupAssignment(
  id: number,
  fields: Partial<GroupRoleAssignmentResponse> = {},
): GroupRoleAssignmentResponse {
  return {
    id,
    group_id: id,
    group_name: `Group ${id}`,
    role_id: 7,
    role_name: "grader",
    scope: "global",
    scope_object_id: null,
    assigned_at: "2026-10-20T09:00:00Z",
    ...fields,
  };
}

/** One page of people and the first of the next, which is what the list asks for. */
const MORE_THAN_A_PAGE = Array.from({ length: ASSIGNEES_PAGE_SIZE + 1 }, (_, index) =>
  userAssignment(index + 1),
);
const FIRST_PAGE = { limit: ASSIGNEES_PAGE_SIZE + 1, offset: 0 };

beforeEach(() => {
  vi.clearAllMocks();
  listRoleUserAssignments.mockResolvedValue([]);
  listRoleGroupAssignments.mockResolvedValue([]);
  vi.spyOn(console, "error").mockImplementation(() => {});
});

const LIST = "Groups and people with this role";

describe("RoleAssignees", () => {
  it("says what the list shows", async () => {
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    expect(
      await screen.findByText("Everyone below can do what this role allows, in the place shown."),
    ).toBeInTheDocument();
  });

  it("heads the columns: the assignee, where the role applies and since when", async () => {
    listRoleUserAssignments.mockResolvedValue([userAssignment(4)]);
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    const table = await screen.findByRole("table", { name: LIST });
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual(["Assignee", "Where it applies", "Since"]);
  });

  it("lists the groups, then the people, with where the role applies and since when", async () => {
    listRoleUserAssignments.mockResolvedValue([
      userAssignment(4, { name: "Sara Ahmed", username: "sara" }),
    ]);
    listRoleGroupAssignments.mockResolvedValue([
      groupAssignment(4, { group_name: "CS staff", scope: "plugin", scope_object_id: "openedx" }),
    ]);
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    const rows = within(await screen.findByRole("table", { name: LIST }))
      .getAllByRole("row")
      .slice(1);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("CS staff");
    expect(rows[0]).toHaveTextContent("Group");
    expect(rows[0]).toHaveTextContent("Plugin · Open edX");
    expect(rows[1]).toHaveTextContent("Sara Ahmed");
    expect(rows[1]).toHaveTextContent("@sara");
    expect(rows[1]).toHaveTextContent("Whole platform");
    expect(rows[1]).toHaveTextContent("Oct 20, 2026");
    expect(listRoleGroupAssignments).toHaveBeenCalledWith("test-token", 7, FIRST_PAGE);
    expect(listRoleUserAssignments).toHaveBeenCalledWith("test-token", 7, FIRST_PAGE);
  });

  it("shows a person's initial beside their name, and an icon beside a group", async () => {
    listRoleUserAssignments.mockResolvedValue([
      userAssignment(4, { name: "sara Ahmed", username: "sara" }),
    ]);
    listRoleGroupAssignments.mockResolvedValue([groupAssignment(4, { group_name: "CS staff" })]);
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    const rows = within(await screen.findByRole("table", { name: LIST }))
      .getAllByRole("row")
      .slice(1);
    expect(within(rows[1]).getByText("S")).toBeInTheDocument();
    expect(rows[1].querySelector("svg")).toBeNull();
    expect(rows[0].querySelector("svg")).not.toBeNull();
    expect(within(rows[0]).queryByText("C")).not.toBeInTheDocument();
  });

  it("shows the scope as it is stored under where the role applies", async () => {
    listRoleUserAssignments.mockResolvedValue([userAssignment(4)]);
    listRoleGroupAssignments.mockResolvedValue([
      groupAssignment(4, { scope: "plugin", scope_object_id: "openedx" }),
    ]);
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    const rows = within(await screen.findByRole("table", { name: LIST }))
      .getAllByRole("row")
      .slice(1);
    expect(within(rows[0]).getByText("plugin:openedx")).toBeInTheDocument();
    expect(within(rows[1]).getByText("global")).toBeInTheDocument();
  });

  it("shows a scope with no name of its own once, not twice", async () => {
    listRoleUserAssignments.mockResolvedValue([userAssignment(4, { scope: "library" })]);
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    const table = await screen.findByRole("table", { name: LIST });
    expect(within(table).getAllByText("library")).toHaveLength(1);
  });

  it("says where a role applies for each kind of place", async () => {
    listRoleUserAssignments.mockResolvedValue([
      userAssignment(4, { user_id: 42, scope: "user", scope_object_id: "42" }),
      userAssignment(5, { user_id: 5, scope: "user", scope_object_id: "42" }),
      userAssignment(6, { scope: "plugin", scope_object_id: "not-loaded" }),
      userAssignment(7, { scope: "course", scope_object_id: "cs101" }),
    ]);
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    const rows = within(await screen.findByRole("table", { name: LIST }))
      .getAllByRole("row")
      .slice(1);
    expect(rows[0]).toHaveTextContent("Their own records");
    expect(rows[1]).toHaveTextContent("User · 42");
    expect(rows[2]).toHaveTextContent("Plugin · not-loaded");
    expect(rows[3]).toHaveTextContent("course · cs101");
  });

  it("names the group, the role and the whitelist a role applies at, and shows an unnamed kind as stored", async () => {
    listRoleUserAssignments.mockResolvedValue([
      userAssignment(4, { scope: "group", scope_object_id: "3" }),
      userAssignment(5, { scope: "role", scope_object_id: "9" }),
      userAssignment(6, { scope: "whitelist", scope_object_id: null }),
      userAssignment(7, { scope: "library", scope_object_id: null }),
    ]);
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    const rows = within(await screen.findByRole("table", { name: LIST }))
      .getAllByRole("row")
      .slice(1);
    expect(rows[0]).toHaveTextContent("Group · 3");
    expect(rows[1]).toHaveTextContent("Role · 9");
    expect(rows[2]).toHaveTextContent("Email whitelist");
    expect(rows[3]).toHaveTextContent("library");
  });

  it("shows nothing but a spinner until both the groups and the people have loaded", async () => {
    listRoleUserAssignments.mockReturnValue(new Promise(() => {}));
    listRoleGroupAssignments.mockResolvedValue([groupAssignment(2, { group_name: "CS staff" })]);
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    expect(await screen.findByRole("status", { name: "Loading who has this role…" })).toBeVisible();
    await act(async () => {});
    expect(screen.queryByText("CS staff")).not.toBeInTheDocument();
  });

  it("adds more groups after the ones shown, above the people, and moves focus to the first", async () => {
    const moreGroups = Array.from({ length: ASSIGNEES_PAGE_SIZE + 1 }, (_, index) =>
      groupAssignment(index + 1),
    );
    listRoleGroupAssignments
      .mockResolvedValueOnce(moreGroups)
      .mockResolvedValueOnce(moreGroups.slice(ASSIGNEES_PAGE_SIZE));
    listRoleUserAssignments.mockResolvedValue([userAssignment(1)]);
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    await userEvent.click(await screen.findByRole("button", { name: "Show more groups" }));

    const added = await screen.findByText(`Group ${ASSIGNEES_PAGE_SIZE + 1}`);
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows[ASSIGNEES_PAGE_SIZE]).toContainElement(added);
    expect(rows[ASSIGNEES_PAGE_SIZE]).toHaveFocus();
    expect(rows[ASSIGNEES_PAGE_SIZE + 1]).toHaveTextContent("Person 1");
  });

  it("says so when no one holds the role", async () => {
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    expect(await screen.findByText("No one has this role yet.")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: LIST })).not.toBeInTheDocument();
  });

  it("shows one page of people, and adds the next when asked for more", async () => {
    listRoleUserAssignments
      .mockResolvedValueOnce(MORE_THAN_A_PAGE)
      .mockResolvedValueOnce(MORE_THAN_A_PAGE.slice(ASSIGNEES_PAGE_SIZE));
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    const list = await screen.findByRole("table", { name: LIST });
    expect(within(list).getAllByRole("row").slice(1)).toHaveLength(ASSIGNEES_PAGE_SIZE);
    await userEvent.click(screen.getByRole("button", { name: "Show more people" }));

    expect(await within(list).findByText(`Person ${ASSIGNEES_PAGE_SIZE + 1}`)).toBeInTheDocument();
    expect(listRoleUserAssignments).toHaveBeenLastCalledWith("test-token", 7, {
      limit: ASSIGNEES_PAGE_SIZE + 1,
      offset: ASSIGNEES_PAGE_SIZE,
    });
    expect(screen.queryByRole("button", { name: "Show more people" })).not.toBeInTheDocument();
  });

  it("moves focus to the first row added only once, leaving it where the user puts it next", async () => {
    listRoleUserAssignments
      .mockResolvedValueOnce(MORE_THAN_A_PAGE)
      .mockResolvedValueOnce([...MORE_THAN_A_PAGE.slice(ASSIGNEES_PAGE_SIZE), ...MORE_THAN_A_PAGE]);
    const { rerender } = renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show more people" }));
    await waitFor(() =>
      expect(screen.getAllByRole("row").slice(1)[ASSIGNEES_PAGE_SIZE]).toHaveFocus(),
    );

    const more = screen.getByRole("button", { name: "Show more people" });
    more.focus();
    // A bare provider, as renderWithIntl renders, so the list stays mounted and renders again.
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <RoleAssignees roleId={7} canRevoke={false} />
      </NextIntlClientProvider>,
    );

    expect(more).toHaveFocus();
  });

  it("offers no more when everyone fits on one page", async () => {
    listRoleUserAssignments.mockResolvedValue(MORE_THAN_A_PAGE.slice(0, ASSIGNEES_PAGE_SIZE));
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    await screen.findByRole("table", { name: LIST });
    expect(screen.queryByRole("button", { name: /Show more/ })).not.toBeInTheDocument();
  });

  it("says so when the people can't be loaded, and still lists the groups", async () => {
    listRoleUserAssignments.mockRejectedValue(new Error("down"));
    listRoleGroupAssignments.mockResolvedValue([groupAssignment(2, { group_name: "CS staff" })]);
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the people with this role. Try again later.",
    );
    expect(screen.getByText("CS staff")).toBeInTheDocument();
    expect(screen.queryByText("No one has this role yet.")).not.toBeInTheDocument();
  });

  it("keeps the rows shown and says so when more can't be loaded", async () => {
    listRoleUserAssignments
      .mockResolvedValueOnce(MORE_THAN_A_PAGE)
      .mockRejectedValueOnce(new Error("down"));
    renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

    await userEvent.click(await screen.findByRole("button", { name: "Show more people" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load more. Try again.");
    expect(screen.getByText("Person 1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show more people" })).toBeInTheDocument();
  });

  it("starts again for another role, ignoring a page of the first still on its way", async () => {
    let finishNextPage: (page: UserRoleAssignmentResponse[]) => void = () => {};
    listRoleUserAssignments
      .mockResolvedValueOnce(MORE_THAN_A_PAGE)
      .mockReturnValueOnce(
        new Promise<UserRoleAssignmentResponse[]>((resolve) => (finishNextPage = resolve)),
      )
      .mockResolvedValue([userAssignment(900, { name: "Omar Farooq" })]);
    const { rerender } = renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show more people" }));

    // A bare provider, as renderWithIntl renders, so the list stays mounted.
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <RoleAssignees roleId={8} canRevoke={false} />
      </NextIntlClientProvider>,
    );
    expect(await screen.findByText("Omar Farooq")).toBeInTheDocument();
    await act(async () => finishNextPage(MORE_THAN_A_PAGE.slice(ASSIGNEES_PAGE_SIZE)));

    expect(screen.getAllByRole("row").slice(1)).toHaveLength(1);
    expect(listRoleUserAssignments).toHaveBeenLastCalledWith("test-token", 8, FIRST_PAGE);
  });

  describe("revoking", () => {
    beforeEach(() => {
      listRoleGroupAssignments.mockResolvedValue([groupAssignment(2, { group_name: "CS staff" })]);
      listRoleUserAssignments.mockResolvedValue([
        userAssignment(4, { name: "Sara Ahmed" }),
        userAssignment(5, { name: "Omar Farooq" }),
      ]);
      revokeUserRoleAssignment.mockResolvedValue(undefined);
      revokeGroupRoleAssignment.mockResolvedValue(undefined);
    });

    it("adds an Actions column for someone who may revoke the role", async () => {
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      const table = await screen.findByRole("table", { name: LIST });
      expect(
        within(table)
          .getAllByRole("columnheader")
          .map((header) => header.textContent),
      ).toEqual(["Assignee", "Where it applies", "Since", "Actions"]);
    });

    it("offers no Revoke to someone who may not revoke the role", async () => {
      renderWithIntl(<RoleAssignees roleId={7} canRevoke={false} />);

      await screen.findByText("Sara Ahmed");
      expect(screen.queryByRole("button", { name: /Revoke/ })).not.toBeInTheDocument();
    });

    it("asks before revoking, naming the person and where the role applies", async () => {
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke role from Sara Ahmed" }),
      );

      const dialog = screen.getByRole("dialog", { name: "Revoke this role from Sara Ahmed?" });
      expect(dialog).toHaveTextContent(
        "Sara Ahmed will no longer have this role at: Whole platform. This takes effect right away.",
      );
      expect(revokeUserRoleAssignment).not.toHaveBeenCalled();
    });

    it("revokes nothing when the question is cancelled", async () => {
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke role from Sara Ahmed" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(screen.getByText("Sara Ahmed")).toBeInTheDocument();
      expect(revokeUserRoleAssignment).not.toHaveBeenCalled();
    });

    it("revokes the role from the person and drops only their row", async () => {
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke role from Sara Ahmed" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      await waitFor(() => expect(screen.queryByText("Sara Ahmed")).not.toBeInTheDocument());
      expect(revokeUserRoleAssignment).toHaveBeenCalledWith("test-token", 7, 4);
      expect(revokeGroupRoleAssignment).not.toHaveBeenCalled();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(screen.getByText("Omar Farooq")).toBeInTheDocument();
      expect(screen.getByText("CS staff")).toBeInTheDocument();
    });

    it("revokes the role from a group, saying its members lose it", async () => {
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke role from CS staff" }),
      );
      expect(screen.getByRole("dialog")).toHaveTextContent(
        "Everyone in CS staff will no longer have this role through the group at: Whole platform.",
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      await waitFor(() => expect(screen.queryByText("CS staff")).not.toBeInTheDocument());
      expect(revokeGroupRoleAssignment).toHaveBeenCalledWith("test-token", 7, 2);
      expect(revokeUserRoleAssignment).not.toHaveBeenCalled();
    });

    it("keeps the row and says so when revoking fails", async () => {
      revokeUserRoleAssignment.mockRejectedValue(new Error("down"));
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke role from Sara Ahmed" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Couldn't revoke the role. Try again.",
      );
      expect(screen.getByText("Sara Ahmed")).toBeInTheDocument();
    });

    it("drops the row when the role was already revoked", async () => {
      revokeUserRoleAssignment.mockRejectedValue(
        new ApiRequestError({ message: "Not found", fieldErrors: {} }, 404),
      );
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke role from Sara Ahmed" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      await waitFor(() => expect(screen.queryByText("Sara Ahmed")).not.toBeInTheDocument());
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    it("moves focus to the next row once the role is revoked from an assignee, or the one before the last", async () => {
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke role from Sara Ahmed" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));
      await waitFor(() => expect(screen.getAllByRole("row").slice(1)[1]).toHaveFocus());
      expect(screen.getAllByRole("row").slice(1)[1]).toHaveTextContent("Omar Farooq");

      await userEvent.click(screen.getByRole("button", { name: "Revoke role from Omar Farooq" }));
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));
      await waitFor(() => expect(screen.getAllByRole("row")[1]).toHaveFocus());
      expect(screen.getAllByRole("row")[1]).toHaveTextContent("CS staff");
    });

    it("does not pull focus back to an added row when the question is cancelled", async () => {
      listRoleGroupAssignments.mockResolvedValue([]);
      listRoleUserAssignments
        .mockReset()
        .mockResolvedValueOnce(MORE_THAN_A_PAGE)
        .mockResolvedValueOnce(MORE_THAN_A_PAGE.slice(ASSIGNEES_PAGE_SIZE));
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);
      await userEvent.click(await screen.findByRole("button", { name: "Show more people" }));
      await waitFor(() =>
        expect(screen.getAllByRole("row").slice(1)[ASSIGNEES_PAGE_SIZE]).toHaveFocus(),
      );

      await userEvent.click(screen.getByRole("button", { name: "Revoke role from Person 1" }));
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

      expect(screen.getAllByRole("row").slice(1)[ASSIGNEES_PAGE_SIZE]).not.toHaveFocus();
    });

    it("asks for the next page from where the list now ends after the role is revoked from an assignee", async () => {
      listRoleGroupAssignments.mockResolvedValue([]);
      listRoleUserAssignments
        .mockReset()
        .mockResolvedValueOnce(MORE_THAN_A_PAGE)
        .mockResolvedValueOnce(MORE_THAN_A_PAGE.slice(ASSIGNEES_PAGE_SIZE));
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke role from Person 1" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));
      await waitFor(() => expect(screen.queryByText("Person 1")).not.toBeInTheDocument());
      await userEvent.click(screen.getByRole("button", { name: "Show more people" }));

      await screen.findByText(`Person ${ASSIGNEES_PAGE_SIZE + 1}`);
      expect(listRoleUserAssignments).toHaveBeenLastCalledWith("test-token", 7, {
        limit: ASSIGNEES_PAGE_SIZE + 1,
        offset: ASSIGNEES_PAGE_SIZE - 1,
      });
    });

    it("offers more, not the empty message, when the rows shown are gone but more remain", async () => {
      listRoleGroupAssignments.mockResolvedValue([
        groupAssignment(1),
        ...Array.from({ length: ASSIGNEES_PAGE_SIZE }, (_, index) => groupAssignment(index + 2)),
      ]);
      listRoleUserAssignments.mockResolvedValue([]);
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);
      await screen.findByRole("table", { name: LIST });

      // Plain clicks: a full page of rows goes through the dialog, which is slow with userEvent.
      for (let id = 1; id <= ASSIGNEES_PAGE_SIZE; id += 1) {
        fireEvent.click(screen.getByRole("button", { name: `Revoke role from Group ${id}` }));
        fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
        await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      }

      expect(screen.queryByText("No one has this role yet.")).not.toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Show more groups" })).toBeInTheDocument();
    }, 30000);

    it("warns when the role is the signed-in user's own", async () => {
      listRoleUserAssignments.mockResolvedValue([
        userAssignment(4, { user_id: SIGNED_IN_USER_ID, name: "Fatima Saleem" }),
      ]);
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke role from Fatima Saleem" }),
      );

      expect(screen.getByRole("dialog")).toHaveTextContent(
        "This is your own access. You may not be able to manage roles afterwards.",
      );
    });

    it("warns when the role is held at the person's own records, and not otherwise", async () => {
      listRoleUserAssignments.mockResolvedValue([
        userAssignment(4, { user_id: 4, name: "Sara Ahmed", scope: "user", scope_object_id: "4" }),
        userAssignment(5, { name: "Omar Farooq" }),
      ]);
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke role from Sara Ahmed" }),
      );
      const warning = "may lose access to their own conversations, AI keys and files.";
      expect(screen.getByRole("dialog")).toHaveTextContent(`Sara Ahmed ${warning}`);
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

      await userEvent.click(screen.getByRole("button", { name: "Revoke role from Omar Farooq" }));
      expect(screen.getByRole("dialog")).not.toHaveTextContent(warning);
      expect(screen.getByRole("dialog")).not.toHaveTextContent("This is your own access.");
    });

    it("says no one has the role once it is revoked from the last assignee, and moves focus there", async () => {
      listRoleGroupAssignments.mockResolvedValue([]);
      listRoleUserAssignments.mockResolvedValue([userAssignment(4, { name: "Sara Ahmed" })]);
      renderWithIntl(<RoleAssignees roleId={7} canRevoke />);

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke role from Sara Ahmed" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      const empty = await screen.findByText("No one has this role yet.");
      await waitFor(() => expect(empty).toHaveFocus());
    });
  });
});
