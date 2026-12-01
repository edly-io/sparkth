import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import userEvent from "@testing-library/user-event";
import en from "@/core/i18n/catalogs/en";
import { renderWithIntl } from "@/tests/intl";
import type {
  GroupRoleAssignmentResponse,
  UserRoleAssignmentResponse,
} from "@/core/permissions/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const client = vi.hoisted(() => ({
  listRoleUserAssignments: vi.fn(),
  listRoleGroupAssignments: vi.fn(),
}));
vi.mock("@/core/permissions/client", () => client);
vi.mock("@/core/plugins/context", () => ({
  usePluginContext: () => ({
    plugins: [{ plugin_name: "openedx", display: { display_name: "Open edX" } }],
  }),
}));
const { listRoleUserAssignments, listRoleGroupAssignments } = client;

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
    renderWithIntl(<RoleAssignees roleId={7} />);

    expect(
      await screen.findByText("Everyone below can do what this role allows, in the place shown."),
    ).toBeInTheDocument();
  });

  it("heads the columns: the assignee, where the role applies and since when", async () => {
    listRoleUserAssignments.mockResolvedValue([userAssignment(4)]);
    renderWithIntl(<RoleAssignees roleId={7} />);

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
    renderWithIntl(<RoleAssignees roleId={7} />);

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

  it("says where a role applies for each kind of place", async () => {
    listRoleUserAssignments.mockResolvedValue([
      userAssignment(4, { user_id: 42, scope: "user", scope_object_id: "42" }),
      userAssignment(5, { user_id: 5, scope: "user", scope_object_id: "42" }),
      userAssignment(6, { scope: "plugin", scope_object_id: "not-loaded" }),
      userAssignment(7, { scope: "course", scope_object_id: "cs101" }),
    ]);
    renderWithIntl(<RoleAssignees roleId={7} />);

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
    renderWithIntl(<RoleAssignees roleId={7} />);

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
    renderWithIntl(<RoleAssignees roleId={7} />);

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
    renderWithIntl(<RoleAssignees roleId={7} />);

    await userEvent.click(await screen.findByRole("button", { name: "Show more groups" }));

    const added = await screen.findByText(`Group ${ASSIGNEES_PAGE_SIZE + 1}`);
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows[ASSIGNEES_PAGE_SIZE]).toContainElement(added);
    expect(rows[ASSIGNEES_PAGE_SIZE]).toHaveFocus();
    expect(rows[ASSIGNEES_PAGE_SIZE + 1]).toHaveTextContent("Person 1");
  });

  it("says so when no one holds the role", async () => {
    renderWithIntl(<RoleAssignees roleId={7} />);

    expect(await screen.findByText("No one has this role yet.")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: LIST })).not.toBeInTheDocument();
  });

  it("shows one page of people, and adds the next when asked for more", async () => {
    listRoleUserAssignments
      .mockResolvedValueOnce(MORE_THAN_A_PAGE)
      .mockResolvedValueOnce(MORE_THAN_A_PAGE.slice(ASSIGNEES_PAGE_SIZE));
    renderWithIntl(<RoleAssignees roleId={7} />);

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
    const { rerender } = renderWithIntl(<RoleAssignees roleId={7} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show more people" }));
    await waitFor(() =>
      expect(screen.getAllByRole("row").slice(1)[ASSIGNEES_PAGE_SIZE]).toHaveFocus(),
    );

    const more = screen.getByRole("button", { name: "Show more people" });
    more.focus();
    // A bare provider, as renderWithIntl renders, so the list stays mounted and renders again.
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <RoleAssignees roleId={7} />
      </NextIntlClientProvider>,
    );

    expect(more).toHaveFocus();
  });

  it("offers no more when everyone fits on one page", async () => {
    listRoleUserAssignments.mockResolvedValue(MORE_THAN_A_PAGE.slice(0, ASSIGNEES_PAGE_SIZE));
    renderWithIntl(<RoleAssignees roleId={7} />);

    await screen.findByRole("table", { name: LIST });
    expect(screen.queryByRole("button", { name: /Show more/ })).not.toBeInTheDocument();
  });

  it("says so when the people can't be loaded, and still lists the groups", async () => {
    listRoleUserAssignments.mockRejectedValue(new Error("down"));
    listRoleGroupAssignments.mockResolvedValue([groupAssignment(2, { group_name: "CS staff" })]);
    renderWithIntl(<RoleAssignees roleId={7} />);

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
    renderWithIntl(<RoleAssignees roleId={7} />);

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
    const { rerender } = renderWithIntl(<RoleAssignees roleId={7} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show more people" }));

    // A bare provider, as renderWithIntl renders, so the list stays mounted.
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <RoleAssignees roleId={8} />
      </NextIntlClientProvider>,
    );
    expect(await screen.findByText("Omar Farooq")).toBeInTheDocument();
    await act(async () => finishNextPage(MORE_THAN_A_PAGE.slice(ASSIGNEES_PAGE_SIZE)));

    expect(screen.getAllByRole("row").slice(1)).toHaveLength(1);
    expect(listRoleUserAssignments).toHaveBeenLastCalledWith("test-token", 8, FIRST_PAGE);
  });
});
