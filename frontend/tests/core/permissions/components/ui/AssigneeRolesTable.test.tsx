import { afterEach, describe, it, expect, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import type { AssigneeRoles } from "@/core/permissions/assignees";
import { AssigneeRolesTable } from "@/core/permissions/components/ui/AssigneeRolesTable";
import { useFocusByKey } from "@/core/permissions/hooks";
import type { RoleAssignmentResponse } from "@/core/permissions/types";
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

const SARA: AssigneeRoles = {
  id: 17,
  name: "Sara Ahmed",
  username: "sara",
  assignments: [
    SARA_AS_ADMIN,
    {
      ...SARA_AS_ADMIN,
      id: 9,
      role_id: 5,
      role_name: "course_author",
      scope: "plugin",
      scope_object_id: "openedx",
      source: "group",
      group_id: 3,
      group_name: "CS staff",
      assigned_at: "2026-10-20T09:00:00Z",
    },
    {
      ...SARA_AS_ADMIN,
      id: 4,
      role_id: 8,
      role_name: "plugin_user",
      scope: "plugin",
      scope_object_id: "compose",
    },
    {
      ...SARA_AS_ADMIN,
      id: 5,
      role_id: 8,
      role_name: "plugin_user",
      source: "system",
    },
  ],
};

const OMAR: AssigneeRoles = {
  id: 18,
  name: "Omar Farooq",
  username: "omar",
  assignments: [
    { ...SARA_AS_ADMIN, id: 6, assignee_id: 18, scope: "conversation", scope_object_id: "9" },
  ],
};

/** The assignee roles table, with a button that focuses Omar's row. */
function AssigneesTable({
  assignees,
  onRevoke,
}: {
  /** The assignees to list, in the order shown. */
  assignees: AssigneeRoles[];
  /** Adds Revoke to the roles a user granted, and is told which one was chosen. */
  onRevoke?: (assignment: RoleAssignmentResponse) => void;
}) {
  const { getRef, focus } = useFocusByKey();
  return (
    <>
      <AssigneeRolesTable assignees={assignees} getRowRef={getRef} onRevoke={onRevoke} />
      <button onClick={() => focus(String(OMAR.id))}>Focus</button>
    </>
  );
}

function renderTable(
  assignees: AssigneeRoles[],
  onRevoke?: (assignment: RoleAssignmentResponse) => void,
) {
  renderWithIntl(<AssigneesTable assignees={assignees} onRevoke={onRevoke} />);
  return screen.getByRole("table", { name: "Who has access" });
}

/** The rows of an assignee's roles: the rows of their group after their own and the headings. */
function getRoleRows(name: string) {
  return within(screen.getByRole("rowgroup", { name })).getAllByRole("row").slice(2);
}

describe("AssigneeRolesTable", () => {
  afterEach(() => {
    PLUGIN_PERMISSION_SCOPES.clear();
  });

  it("lists each assignee once, with their username and a chip for each role they hold", () => {
    const table = renderTable([SARA, OMAR]);

    const sara = within(table).getByRole("row", { name: /Sara Ahmed/ });
    expect(within(sara).getByText("@sara")).toBeInTheDocument();
    expect(within(sara).getByText("Admin")).toBeInTheDocument();
    expect(within(sara).getByText("Course author")).toBeInTheDocument();
    expect(within(sara).getByText("Plugin user · 2 places")).toBeInTheDocument();
    const omar = within(table).getByRole("row", { name: /Omar Farooq/ });
    expect(within(omar).getByText("@omar")).toBeInTheDocument();
    expect(within(omar).getByText("Admin")).toBeInTheDocument();
  });

  it("counts a role held twice at the same scope once", () => {
    const table = renderTable([
      {
        ...OMAR,
        assignments: [
          SARA_AS_ADMIN,
          { ...SARA_AS_ADMIN, id: 9, source: "group", group_id: 3, group_name: "CS staff" },
        ],
      },
    ]);

    const omar = within(table).getByRole("row", { name: /Omar Farooq/ });
    expect(within(omar).getByText("Admin")).toBeInTheDocument();
    expect(within(omar).queryByText(/places/)).not.toBeInTheDocument();
  });

  it("starts with every assignee's roles hidden", () => {
    renderTable([SARA, OMAR]);

    expect(screen.getByRole("button", { name: "Show the roles of Sara Ahmed" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(getRoleRows("Sara Ahmed")).toHaveLength(0);
    expect(getRoleRows("Omar Farooq")).toHaveLength(0);
  });

  it("shows one assignee's roles under their own headings when asked, and hides them again", async () => {
    const table = renderTable([SARA, OMAR]);
    const getHeadings = () =>
      within(table)
        .getAllByRole("columnheader")
        .map((header) => header.textContent);
    expect(getHeadings()).toEqual(["Role details", "Assignee", "Roles"]);

    await userEvent.click(screen.getByRole("button", { name: "Show the roles of Sara Ahmed" }));

    expect(getHeadings().slice(3)).toEqual([
      "Role",
      "Where it applies",
      "How they got it",
      "Since",
    ]);

    const [admin] = getRoleRows("Sara Ahmed");
    expect(getRoleRows("Sara Ahmed")).toHaveLength(4);
    expect(within(admin).getByRole("link", { name: "Admin" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/roles/role?id=2",
    );
    expect(within(admin).getByText("Whole platform")).toBeInTheDocument();
    expect(within(admin).getByText("global")).toBeInTheDocument();
    expect(within(admin).getByText("Oct 2, 2026")).toBeInTheDocument();
    expect(getRoleRows("Omar Farooq")).toHaveLength(0);

    await userEvent.click(screen.getByRole("button", { name: "Hide the roles of Sara Ahmed" }));

    expect(getRoleRows("Sara Ahmed")).toHaveLength(0);
  });

  it("says how each role was got, naming the group for one held through a group", async () => {
    renderTable([SARA]);

    await userEvent.click(screen.getByRole("button", { name: "Show the roles of Sara Ahmed" }));

    const [admin, courseAuthor, , pluginUserBySystem] = getRoleRows("Sara Ahmed");
    expect(within(admin).getByText("Granted by a user")).toBeInTheDocument();
    expect(within(courseAuthor).getByText("Granted by a group")).toBeInTheDocument();
    expect(within(courseAuthor).getByText("CS staff")).toBeInTheDocument();
    expect(within(courseAuthor).getByText("plugin:openedx")).toBeInTheDocument();
    expect(within(pluginUserBySystem).getByText("Granted by the system")).toBeInTheDocument();
  });

  it("offers to revoke the roles granted by a user, and says which one was chosen", async () => {
    const onRevoke = vi.fn();
    renderTable([SARA], onRevoke);
    await userEvent.click(screen.getByRole("button", { name: "Show the roles of Sara Ahmed" }));

    expect(screen.getByRole("columnheader", { name: "Actions" })).toBeInTheDocument();
    expect(
      screen.getAllByRole("button", { name: /^Revoke/ }).map((button) => button.ariaLabel),
    ).toEqual(["Revoke Admin from Sara Ahmed", "Revoke Plugin user from Sara Ahmed"]);
    await userEvent.click(screen.getByRole("button", { name: "Revoke Admin from Sara Ahmed" }));

    expect(onRevoke).toHaveBeenCalledExactlyOnceWith(SARA_AS_ADMIN);
  });

  it("offers no Revoke button and no Actions column without onRevoke", async () => {
    renderTable([SARA]);

    await userEvent.click(screen.getByRole("button", { name: "Show the roles of Sara Ahmed" }));

    expect(screen.queryByRole("button", { name: /^Revoke/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Actions" })).not.toBeInTheDocument();
  });

  it("moves focus to the row of the assignee's key", async () => {
    renderTable([SARA, OMAR]);

    await userEvent.click(screen.getByRole("button", { name: "Focus" }));

    expect(screen.getByRole("row", { name: /Omar Farooq/ })).toHaveFocus();
  });

  it("shows a scope it has no name for with a capital letter", async () => {
    renderTable([OMAR]);

    await userEvent.click(screen.getByRole("button", { name: "Show the roles of Omar Farooq" }));

    const [role] = getRoleRows("Omar Farooq");
    expect(within(role).getByText("Conversation")).toBeInTheDocument();
    expect(within(role).getByText("conversation:9")).toBeInTheDocument();
  });

  it("shows a scope a plugin registered by its name only, without the object's id", async () => {
    PLUGIN_PERMISSION_SCOPES.set("compose", [
      {
        name: "conversation",
        useObjectLabel: () => "Which conversation",
        parent: "user",
        listObjects: vi.fn(),
      },
    ]);
    renderTable([OMAR]);

    await userEvent.click(screen.getByRole("button", { name: "Show the roles of Omar Farooq" }));

    const [role] = getRoleRows("Omar Farooq");
    expect(within(role).getByText("Conversation")).toBeInTheDocument();
    expect(within(role).queryByText("conversation:9")).not.toBeInTheDocument();
  });
});
