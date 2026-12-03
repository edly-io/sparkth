import { describe, it, expect, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";
import { RoleAssignmentTable } from "@/core/permissions/components/ui/RoleAssignmentTable";
import type { RoleAssignmentResponse } from "@/core/permissions/types";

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

const CS_STAFF_AS_COURSE_AUTHOR: RoleAssignmentResponse = {
  id: 1,
  assignee_type: "group",
  assignee_id: 3,
  assignee_name: "CS staff",
  assignee_username: "cs",
  role_id: 5,
  role_name: "course_author",
  scope: "plugin",
  scope_object_id: "openedx",
  source: "user",
  assigned_at: "2026-10-20T09:00:00Z",
};

function renderTable(assignments: RoleAssignmentResponse[]) {
  renderWithIntl(<RoleAssignmentTable rows={assignments} />);
  return screen.getByRole("table", { name: "Who has access" });
}

describe("RoleAssignmentTable", () => {
  it("heads its columns Assignee, Role, Where it applies, How they got it and Since", () => {
    const table = renderTable([SARA_AS_ADMIN]);

    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual(["Assignee", "Role", "Where it applies", "How they got it", "Since"]);
  });

  it("says a role someone gave was given directly", () => {
    const table = renderTable([SARA_AS_ADMIN]);

    const row = within(table).getByRole("row", { name: /Sara Ahmed/ });
    expect(within(row).getByText("Given directly")).toBeInTheDocument();
  });

  it("says a role the system gave was granted by the system", () => {
    const table = renderTable([{ ...SARA_AS_ADMIN, role_name: "sparkth_user", source: "system" }]);

    const row = within(table).getByRole("row", { name: /Sara Ahmed/ });
    expect(within(row).getByText("Granted by the system")).toBeInTheDocument();
    expect(within(row).queryByText("Given directly")).not.toBeInTheDocument();
  });

  it("shows a person's assignment: their name, the role, the place and the day it was given", () => {
    const table = renderTable([SARA_AS_ADMIN]);

    const row = within(table).getByRole("row", { name: /Sara Ahmed/ });
    expect(within(row).getByRole("link", { name: "Admin" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/roles/role?id=2",
    );
    expect(within(row).getByText("Whole platform")).toBeInTheDocument();
    expect(within(row).getByText("global")).toBeInTheDocument();
    expect(within(row).getByText("Oct 2, 2026")).toBeInTheDocument();
    expect(within(row).queryByText("Group")).not.toBeInTheDocument();
  });

  it("marks a group's assignment as a group and shows the object it is scoped to", () => {
    const table = renderTable([CS_STAFF_AS_COURSE_AUTHOR]);

    const row = within(table).getByRole("row", { name: /CS staff/ });
    expect(within(row).getByText("Group")).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: "Course author" })).toBeInTheDocument();
    expect(within(row).getByText("Plugin")).toBeInTheDocument();
    expect(within(row).getByText("plugin:openedx")).toBeInTheDocument();
  });

  it("shows a scope kind it has no name for as it is", () => {
    const table = renderTable([{ ...SARA_AS_ADMIN, scope: "conversation", scope_object_id: "9" }]);

    const row = within(table).getByRole("row", { name: /Sara Ahmed/ });
    expect(within(row).getByText("conversation")).toBeInTheDocument();
    expect(within(row).getByText("conversation:9")).toBeInTheDocument();
  });

  it("names a user's scope User, with the user's id in the code", () => {
    const table = renderTable([{ ...SARA_AS_ADMIN, scope: "user", scope_object_id: "17" }]);

    const row = within(table).getByRole("row", { name: /Sara Ahmed/ });
    expect(within(row).getByText("User")).toBeInTheDocument();
    expect(within(row).getByText("user:17")).toBeInTheDocument();
  });

  it("names the registration whitelist", () => {
    const table = renderTable([{ ...SARA_AS_ADMIN, scope: "whitelist" }]);

    expect(within(table).getByText("Registration whitelist")).toBeInTheDocument();
  });

  it("moves focus to the row it is asked to", () => {
    renderWithIntl(
      <RoleAssignmentTable
        rows={[SARA_AS_ADMIN, CS_STAFF_AS_COURSE_AUTHOR]}
        focusedRow={CS_STAFF_AS_COURSE_AUTHOR}
      />,
    );

    expect(screen.getByRole("row", { name: /CS staff/ })).toHaveFocus();
  });

  it("keeps two members of a group apart when they hold its role", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    const throughGroup: RoleAssignmentResponse = {
      ...SARA_AS_ADMIN,
      id: 9,
      source: "group",
      group_id: 3,
      group_name: "CS staff",
    };

    renderTable([
      throughGroup,
      { ...throughGroup, assignee_id: 18, assignee_name: "Omar Farooq", assignee_username: "omar" },
      { ...SARA_AS_ADMIN, id: 9 },
    ]);

    expect(consoleError).not.toHaveBeenCalled();
  });

  it("keeps a person's and a group's assignment apart when they share an id", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});

    renderTable([SARA_AS_ADMIN, CS_STAFF_AS_COURSE_AUTHOR]);

    expect(consoleError).not.toHaveBeenCalled();
  });
});
