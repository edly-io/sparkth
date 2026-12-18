import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { ApiRequestError } from "@/lib/api";
import type { GroupResponse, PermissionResponse, RoleResponse } from "@/core/permissions/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const nav = vi.hoisted(() => ({ query: "" }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(nav.query) }));
const client = vi.hoisted(() => ({
  listRoles: vi.fn(),
  listGroups: vi.fn(),
  listPermissions: vi.fn(),
  createRole: vi.fn(),
  assignRoleToUsers: vi.fn(),
  assignRoleToGroups: vi.fn(),
}));
vi.mock("@/core/permissions/client", () => client);
const checkPermissions = vi.hoisted(() => vi.fn());
vi.mock("@/lib/permissions/client", () => ({ checkPermissions }));
const listUsers = vi.hoisted(() => vi.fn());
vi.mock("@/core/users/client", () => ({ listUsers }));
const OPENEDX = {
  plugin_name: "openedx",
  display: { display_name: "Open edX", description: "", icon: null },
};
const pluginContext = vi.hoisted(() => ({
  plugins: [] as { plugin_name: string; display: { display_name: string } }[],
  loading: false,
  error: null as string | null,
}));
vi.mock("@/core/plugins/context", () => ({ usePluginContext: () => pluginContext }));
const {
  listRoles,
  listGroups,
  listPermissions,
  createRole,
  assignRoleToUsers,
  assignRoleToGroups,
} = client;

/** Answers every permission check, refusing the `refused` permissions. */
function answerChecks(refused: string[] = []) {
  checkPermissions.mockImplementation((_token: string, checks: { permission: string }[]) =>
    Promise.resolve(checks.map(({ permission }) => !refused.includes(permission))),
  );
}

import AssignRolePage from "@/app/dashboard/permissions/assign/AssignRolePage";

const COURSE_AUTHOR: RoleResponse = {
  id: 5,
  name: "course_author",
  description: "Writes and edits courses",
  permissions: ["plugin.use"],
  is_builtin: false,
  is_default: false,
  user_count: 0,
  group_count: 0,
  risks: [],
};
const USE_PLUGINS: PermissionResponse = {
  name: "plugin.use",
  label: "Use plugins",
  description: "",
  category: "Plugins",
  risks: [],
  requires: [],
  scopes: ["global", "group", "plugin"],
};
const SPARKTH_USER: RoleResponse = {
  ...COURSE_AUTHOR,
  id: 2,
  name: "sparkth_user",
  description: "Their own records",
  is_builtin: true,
  is_default: true,
};
const CS_STAFF: GroupResponse = {
  id: 3,
  name: "CS staff",
  description: "Computer science",
  member_count: 0,
  role_count: 0,
};
const MATH: GroupResponse = {
  id: 4,
  name: "Math instructors",
  description: null,
  member_count: 0,
  role_count: 0,
};

/** Picks a group from the group search's list. */
async function pickGroup(name: RegExp) {
  await userEvent.click(screen.getByRole("combobox", { name: "Find groups" }));
  await userEvent.click(screen.getByRole("option", { name }));
}

/** Picks the user the search finds. */
async function pickUser() {
  await userEvent.type(screen.getByRole("combobox", { name: "Find users" }), "sa");
  await userEvent.click(await screen.findByRole("option", { name: /Sara Ahmed/ }));
}

/** Picks a role from the role search's list. */
async function pickRole(name: RegExp) {
  await userEvent.click(screen.getByRole("combobox", { name: "Find a role" }));
  await userEvent.click(screen.getByRole("option", { name }));
}

/** Shows the page once it has loaded. */
async function renderLoaded() {
  renderWithIntl(<AssignRolePage />);
  await screen.findByRole("combobox", { name: "Find users" });
}

/** Shows the page on its Role step, with a user picked. */
async function renderRoleStep() {
  await renderLoaded();
  await pickUser();
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
}

/** Shows the page on its Where step, with a group and a role picked. */
async function renderWhereStep() {
  await renderLoaded();
  await userEvent.click(screen.getByRole("button", { name: "Groups" }));
  await pickGroup(/CS staff/);
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  await pickRole(/Course author/);
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
}

describe("AssignRolePage", () => {
  beforeEach(() => {
    listRoles.mockReset().mockResolvedValue([COURSE_AUTHOR, SPARKTH_USER]);
    listGroups.mockReset().mockResolvedValue([CS_STAFF, MATH]);
    listPermissions.mockReset().mockResolvedValue([USE_PLUGINS]);
    createRole.mockReset();
    nav.query = "";
    assignRoleToUsers.mockReset().mockResolvedValue(undefined);
    assignRoleToGroups.mockReset().mockResolvedValue(undefined);
    pluginContext.plugins = [OPENEDX];
    pluginContext.loading = false;
    pluginContext.error = null;
    checkPermissions.mockReset();
    answerChecks();
    listUsers
      .mockReset()
      .mockResolvedValue([
        { id: 17, name: "Sara Ahmed", username: "sara", email: "sara@example.com" },
      ]);
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("opens on the first of four steps, under the section's breadcrumb", async () => {
    await renderLoaded();

    expect(screen.getByRole("heading", { level: 1, name: "Assign role" })).toBeInTheDocument();
    expect(
      within(screen.getByRole("navigation", { name: "Breadcrumb" })).getByRole("link", {
        name: "People & access",
      }),
    ).toHaveAttribute("href", "/dashboard/permissions/people");
    const [who, role, where, done] = within(
      screen.getByRole("list", { name: "Steps" }),
    ).getAllByRole("listitem");
    expect(who).toHaveTextContent("Who");
    expect(role).toHaveTextContent("Role");
    expect(where).toHaveTextContent("Where");
    expect(done).toHaveTextContent("Done");
    expect(who).toHaveAttribute("aria-current", "step");
    expect(
      within(screen.getByRole("group", { name: "Assign to" })).getAllByRole("button"),
    ).toHaveLength(2);
    expect(screen.queryByRole("combobox", { name: "Find a role" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Back" })).not.toBeInTheDocument();
  });

  it("goes on from the first step only once someone is picked", async () => {
    await renderLoaded();
    const next = screen.getByRole("button", { name: "Next" });
    expect(next).toBeDisabled();

    await pickUser();

    expect(next).toBeEnabled();
  });

  it("assigns the role to several groups instead of users when asked", async () => {
    await renderLoaded();

    await userEvent.click(screen.getByRole("button", { name: "Groups" }));
    expect(screen.getByRole("button", { name: "Groups" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("combobox", { name: "Find users" })).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "Everyone in the groups gets the role. Users who join a group later get it too; users who leave lose it.",
      ),
    ).toBeInTheDocument();
    await pickGroup(/CS staff/);
    await pickGroup(/Math instructors/);

    const picked = within(screen.getByRole("list", { name: "Selected groups" }));
    expect(picked.getAllByRole("listitem").map((group) => group.textContent)).toEqual([
      "CS staff",
      "Math instructors",
    ]);
    expect(screen.getByRole("button", { name: "Next" })).toBeEnabled();
  });

  it("keeps the users picked while the groups are looked at, and needs a group to go on", async () => {
    await renderLoaded();
    await pickUser();
    const next = screen.getByRole("button", { name: "Next" });

    await userEvent.click(screen.getByRole("button", { name: "Groups" }));
    expect(next).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Users" }));

    expect(screen.getByRole("list", { name: "Selected users" })).toHaveTextContent("Sara Ahmed");
    expect(next).toBeEnabled();
  });

  it("says when there are no groups to give the role to", async () => {
    listGroups.mockResolvedValue([]);
    await renderLoaded();

    await userEvent.click(screen.getByRole("button", { name: "Groups" }));

    expect(screen.getByText("No groups yet.")).toBeInTheDocument();
  });

  it("asks for the role on the second step", async () => {
    await renderRoleStep();

    expect(screen.getByRole("heading", { level: 2, name: "Role" })).toHaveFocus();
    const steps = within(screen.getByRole("list", { name: "Steps" })).getAllByRole("listitem");
    expect(steps[0]).toHaveTextContent("Who (finished)");
    expect(steps[1]).toHaveAttribute("aria-current", "step");
    expect(screen.queryByRole("combobox", { name: "Find users" })).not.toBeInTheDocument();
  });

  it("offers every role but the ones everyone gets, and says why", async () => {
    await renderRoleStep();

    await userEvent.click(screen.getByRole("combobox", { name: "Find a role" }));
    expect(screen.getByRole("option", { name: /Course author/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Sparkth user/ })).not.toBeInTheDocument();
    expect(
      screen.getByText("Sparkth user isn't listed: everyone gets it automatically."),
    ).toBeInTheDocument();
  });

  it("creates a role from the note under the roles, and selects it", async () => {
    const grader = { ...COURSE_AUTHOR, id: 9, name: "Grader", description: null };
    createRole.mockResolvedValue(grader);
    await renderRoleStep();

    await userEvent.click(await screen.findByRole("button", { name: "Create a role" }));
    await userEvent.type(screen.getByLabelText("Name"), "Grader");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(createRole).toHaveBeenCalledWith("test-token", { name: "Grader", description: null });
    expect(await screen.findByRole("region", { name: "Selected role" })).toHaveTextContent(
      "Grader",
    );
  });

  it("loads the permissions once, also for a role created with permissions chosen", async () => {
    await renderRoleStep();

    await userEvent.click(await screen.findByRole("button", { name: "Create a role" }));
    await userEvent.click(screen.getByRole("radio", { name: "Choose permissions" }));

    expect(screen.getByRole("checkbox", { name: "Use plugins" })).toBeInTheDocument();
    expect(listPermissions).toHaveBeenCalledTimes(1);
  });

  it("offers to create a role only to someone who may", async () => {
    answerChecks(["role.create"]);
    await renderRoleStep();

    await waitFor(() => expect(checkPermissions).toHaveBeenCalled());
    await act(async () => {});
    expect(screen.queryByRole("button", { name: "Create a role" })).not.toBeInTheDocument();
  });

  it("goes on from the second step only once a role is picked", async () => {
    await renderRoleStep();
    const next = screen.getByRole("button", { name: "Next" });
    expect(next).toBeDisabled();

    await pickRole(/Course author/);

    expect(next).toBeEnabled();
  });

  it("moves through the steps, and back with what was picked kept", async () => {
    await renderLoaded();
    await userEvent.click(screen.getByRole("button", { name: "Groups" }));
    await pickGroup(/CS staff/);
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await pickRole(/Course author/);

    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByRole("heading", { level: 2, name: "Where" })).toHaveFocus();
    const steps = within(screen.getByRole("list", { name: "Steps" })).getAllByRole("listitem");
    expect(steps[1]).toHaveTextContent("Role (finished)");
    expect(steps[2]).toHaveAttribute("aria-current", "step");
    expect(screen.queryByRole("combobox", { name: "Find a role" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Next" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByRole("heading", { level: 2, name: "Role" })).toHaveFocus();
    expect(screen.getByRole("region", { name: "Selected role" })).toHaveTextContent(
      "Course author",
    );
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByRole("heading", { level: 2, name: "Assignee" })).toHaveFocus();
    expect(screen.getByRole("list", { name: "Selected groups" })).toHaveTextContent("CS staff");
  });

  it("moves one step for a double-click on Next, even when the next step is already filled", async () => {
    await renderRoleStep();
    await pickRole(/Course author/);
    await userEvent.click(screen.getByRole("button", { name: "Back" }));

    await userEvent.dblClick(screen.getByRole("button", { name: "Next" }));

    expect(screen.getByRole("heading", { level: 2, name: "Role" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 2, name: "Where" })).not.toBeInTheDocument();
  });

  it("asks where the role applies on the third step, and keeps the scope across Back", async () => {
    await renderWhereStep();

    expect(screen.getByRole("heading", { level: 2, name: "Where" })).toBeInTheDocument();
    expect(
      screen.getByText("A role given for a bigger scope also covers everything inside it."),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Which group" }));
    await userEvent.click(screen.getByRole("option", { name: "Math instructors" }));
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    await userEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(screen.getByRole("radio", { name: /^Group/ })).toBeChecked();
    expect(screen.getByRole("combobox", { name: "Which group" })).toHaveValue("Math instructors");
  });

  it("offers only the scopes the role's permissions can be granted at", async () => {
    await renderWhereStep();

    expect(
      screen.getAllByRole("radio").map((scope) => scope.closest("label")?.textContent),
    ).toEqual([
      "Whole platformEverywhere, including everything listed here.",
      "GroupManage a single group and its members.",
      "PluginOnly inside a single plugin.",
    ]);
  });

  it("offers no scope for a role that has no permissions, and says so", async () => {
    listRoles.mockResolvedValue([{ ...COURSE_AUTHOR, permissions: [] }]);
    await renderWhereStep();

    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "This role has no permissions yet, so it can't be given anywhere. Add permissions to it first.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Assign role" })).toBeDisabled();
  });

  it("forgets the scope when another role is picked", async () => {
    listRoles.mockResolvedValue([COURSE_AUTHOR, { ...COURSE_AUTHOR, id: 6, name: "grader" }]);
    await renderWhereStep();
    await userEvent.click(screen.getByRole("radio", { name: /Whole platform/ }));
    await userEvent.click(screen.getByRole("button", { name: "Back" }));

    await pickRole(/Grader/);
    await userEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(screen.getByRole("radio", { name: /Whole platform/ })).not.toBeChecked();
  });

  it("offers the plugins the dashboard loaded as a scope", async () => {
    await renderWhereStep();

    await userEvent.click(screen.getByRole("radio", { name: /^Plugin/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Which plugin" }));

    expect(screen.getByRole("option", { name: "Open edX" })).toBeInTheDocument();
  });

  it("assigns the role to the users picked, in the scope chosen, and says what was assigned", async () => {
    await renderRoleStep();
    await pickRole(/Course author/);
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await userEvent.click(screen.getByRole("radio", { name: /Whole platform/ }));

    await userEvent.click(screen.getByRole("button", { name: "Assign role" }));

    expect(assignRoleToUsers).toHaveBeenCalledWith("test-token", 5, [17], {
      name: "global",
      object: null,
    });
    expect(
      await screen.findByRole("heading", {
        name: "Course author assigned to Sara Ahmed across the whole platform.",
      }),
    ).toHaveFocus();
    // The focused heading announces it, so the banner is not an alert as well.
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(
      screen.getByText("It works right away and is recorded in the audit log."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to People & access" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/people",
    );
    const [who, role, where, finished] = within(
      screen.getByRole("list", { name: "Steps" }),
    ).getAllByRole("listitem");
    expect(who).toHaveTextContent("Who (finished)");
    expect(role).toHaveTextContent("Role (finished)");
    expect(where).toHaveTextContent("Where (finished)");
    expect(finished).toHaveAttribute("aria-current", "step");
    expect(screen.queryByRole("button", { name: "Back" })).not.toBeInTheDocument();
  });

  it("assigns the role to the groups picked, naming the scope's object", async () => {
    await renderLoaded();
    await userEvent.click(screen.getByRole("button", { name: "Groups" }));
    await pickGroup(/CS staff/);
    await pickGroup(/Math instructors/);
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await pickRole(/Course author/);
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Which group" }));
    await userEvent.click(screen.getByRole("option", { name: "CS staff" }));

    await userEvent.click(screen.getByRole("button", { name: "Assign role" }));

    expect(assignRoleToGroups).toHaveBeenCalledWith("test-token", 5, [3, 4], {
      name: "group",
      object: { id: "3", name: "CS staff" },
    });
    expect(
      await screen.findByRole("heading", {
        name: "Course author assigned to CS staff and Math instructors in the CS staff group.",
      }),
    ).toBeInTheDocument();
  });

  it("assigns only once the scope is complete", async () => {
    await renderWhereStep();
    const assign = screen.getByRole("button", { name: "Assign role" });
    expect(assign).toBeDisabled();

    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));
    expect(assign).toBeDisabled();
    await userEvent.click(screen.getByRole("combobox", { name: "Which group" }));
    await userEvent.click(screen.getByRole("option", { name: "Math instructors" }));

    expect(assign).toBeEnabled();
  });

  it("says so when assigning fails, and stays on the scope step", async () => {
    assignRoleToGroups.mockRejectedValue(new Error("boom"));
    await renderWhereStep();
    await userEvent.click(screen.getByRole("radio", { name: /Whole platform/ }));

    await userEvent.click(screen.getByRole("button", { name: "Assign role" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't assign the role. Try again.",
    );
    expect(screen.getByRole("button", { name: "Assign role" })).toBeEnabled();
    expect(screen.getByRole("radio", { name: /Whole platform/ })).toBeChecked();
  });

  it("says to pick again when something picked no longer exists, and clears it on a new scope", async () => {
    assignRoleToGroups.mockRejectedValue(
      new ApiRequestError({ message: "Group not found", fieldErrors: {} }, 404),
    );
    await renderWhereStep();
    await userEvent.click(screen.getByRole("radio", { name: /Whole platform/ }));

    await userEvent.click(screen.getByRole("button", { name: "Assign role" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The role, or a user or group you selected, no longer exists. Return to the earlier steps and review your selection.",
    );
    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("says a permission in the role can't be given at the scope chosen, not the API's own words", async () => {
    assignRoleToGroups.mockRejectedValue(
      new ApiRequestError(
        { message: "[{'type': 'missing', 'loc': ('body', 'scope')}]", fieldErrors: {} },
        422,
      ),
    );
    await renderWhereStep();
    await userEvent.click(screen.getByRole("radio", { name: /Whole platform/ }));

    await userEvent.click(screen.getByRole("button", { name: "Assign role" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /^A permission in this role can't be given at the scope you chose\. Choose a different scope\.$/,
    );
  });

  it("says nothing was assigned when someone selected already has the role at the scope", async () => {
    assignRoleToGroups.mockRejectedValue(
      new ApiRequestError({ message: "Role already assigned", fieldErrors: {} }, 409),
    );
    await renderWhereStep();
    await userEvent.click(screen.getByRole("radio", { name: /Whole platform/ }));

    await userEvent.click(screen.getByRole("button", { name: "Assign role" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A user or group you selected already has this role at this scope, so nothing was assigned. Return to the first step and remove them.",
    );
  });

  it("says when the role cannot be assigned by this user, and stays on the scope step", async () => {
    assignRoleToGroups.mockRejectedValue(
      new ApiRequestError({ message: "Permission denied", fieldErrors: {} }, 403),
    );
    await renderWhereStep();
    await userEvent.click(screen.getByRole("radio", { name: /Whole platform/ }));

    await userEvent.click(screen.getByRole("button", { name: "Assign role" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "You don't have permission to assign this role. Return to the previous step and select a different role.",
    );
  });

  it("sends the role once, however often Assign role is pressed while it saves", async () => {
    assignRoleToGroups.mockReturnValue(new Promise(() => {}));
    await renderWhereStep();
    await userEvent.click(screen.getByRole("radio", { name: /Whole platform/ }));

    const assign = screen.getByRole("button", { name: "Assign role" });
    await userEvent.click(assign);
    await userEvent.click(assign);

    expect(assign).toBeDisabled();
    expect(assignRoleToGroups).toHaveBeenCalledOnce();
  });

  it("opens the Role step with the role the link names already chosen", async () => {
    nav.query = "role=5";
    await renderRoleStep();

    expect(screen.getByRole("region", { name: "Selected role" })).toHaveTextContent(
      "Course author",
    );
  });

  it("chooses no role when the link names one everyone already gets, and says so", async () => {
    nav.query = "role=2";
    await renderRoleStep();

    expect(screen.queryByRole("region", { name: "Selected role" })).not.toBeInTheDocument();
    expect(
      screen.getByText("The role in the link cannot be assigned. Select a role below."),
    ).toBeInTheDocument();
  });

  it("ignores a link that names no role by its id", async () => {
    nav.query = "role=abc";
    await renderRoleStep();

    expect(screen.queryByText(/The role in the link/)).not.toBeInTheDocument();
  });

  it("goes back to the role's page when it came from there", async () => {
    nav.query = "role=5";
    await renderLoaded();

    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/roles/role?id=5",
    );
  });

  it("opens on groups, with the group the link names already picked", async () => {
    nav.query = "group=3";
    renderWithIntl(<AssignRolePage />);

    expect(await screen.findByRole("button", { name: "Groups" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("list", { name: "Selected groups" })).toHaveTextContent("CS staff");
    expect(screen.getByRole("button", { name: "Next" })).toBeEnabled();
  });

  it("opens on groups with none picked when the link names a group it doesn't offer", async () => {
    nav.query = "group=99";
    renderWithIntl(<AssignRolePage />);

    expect(await screen.findByRole("button", { name: "Groups" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.queryByRole("list", { name: "Selected groups" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("keeps the group the link names unpicked once it is removed", async () => {
    nav.query = "group=3";
    renderWithIntl(<AssignRolePage />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Remove CS staff from the list" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Users" }));
    await userEvent.click(screen.getByRole("button", { name: "Groups" }));

    expect(screen.queryByRole("list", { name: "Selected groups" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("assigns to the group the link names, then leads back to the group's roles", async () => {
    nav.query = "group=3";
    renderWithIntl(<AssignRolePage />);

    await userEvent.click(await screen.findByRole("button", { name: "Next" }));
    await pickRole(/Course author/);
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await userEvent.click(screen.getByRole("radio", { name: /Whole platform/ }));
    await userEvent.click(screen.getByRole("button", { name: "Assign role" }));

    expect(assignRoleToGroups).toHaveBeenCalledWith("test-token", 5, [3], {
      name: "global",
      object: null,
    });
    expect(await screen.findByRole("link", { name: "Back to CS staff" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/groups/group?id=3&tab=roles",
    );
  });

  it("goes back to the group's Roles tab when it came from there", async () => {
    nav.query = "group=3";
    renderWithIntl(<AssignRolePage />);

    expect(await screen.findByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/groups/group?id=3&tab=roles",
    );
  });

  it("picks both a role and a group the link names, and goes back to the role", async () => {
    nav.query = "role=5&group=3";
    renderWithIntl(<AssignRolePage />);

    expect(await screen.findByRole("button", { name: "Groups" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("list", { name: "Selected groups" })).toHaveTextContent("CS staff");
    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/roles/role?id=5",
    );
  });

  it("links back to People & access to cancel", async () => {
    await renderLoaded();

    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/people",
    );
  });

  it.each(["role.assign", "role.read", "user.read", "group.read", "permission.read"])(
    "shows the no-access page to someone without %s",
    async (permission) => {
      answerChecks([permission]);
      renderWithIntl(<AssignRolePage />);

      expect(
        await screen.findByRole("heading", { name: "You don't have access to this page" }),
      ).toBeInTheDocument();
      expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    },
  );

  it("waits for the plugins to load too", () => {
    pluginContext.loading = true;
    renderWithIntl(<AssignRolePage />);

    expect(screen.getByRole("status", { name: "Loading the page…" })).toBeInTheDocument();
  });

  it("still offers the plugins loaded before when loading them again fails", async () => {
    pluginContext.error = "Failed to fetch plugins";
    await renderWhereStep();

    await userEvent.click(screen.getByRole("radio", { name: /^Plugin/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Which plugin" }));

    expect(screen.getByRole("option", { name: "Open edX" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("still opens when the plugins cannot be loaded, and says so under the plugin scope", async () => {
    pluginContext.plugins = [];
    pluginContext.error = "Failed to fetch plugins";
    await renderWhereStep();

    await userEvent.click(screen.getByRole("radio", { name: /^Plugin/ }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Couldn't load the plugins. Try again later.",
    );
    expect(screen.queryByRole("combobox", { name: "Which plugin" })).not.toBeInTheDocument();
  });

  it("shows a spinner while the page loads", () => {
    listRoles.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<AssignRolePage />);

    expect(screen.getByRole("status", { name: "Loading the page…" })).toBeInTheDocument();
  });

  it("says so when the permissions cannot be loaded", async () => {
    listPermissions.mockRejectedValue(new Error("boom"));
    renderWithIntl(<AssignRolePage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the page. Try again later.",
    );
  });

  it("says so when the roles or groups cannot be loaded", async () => {
    listGroups.mockRejectedValue(new Error("boom"));
    renderWithIntl(<AssignRolePage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the page. Try again later.",
    );
  });
});
