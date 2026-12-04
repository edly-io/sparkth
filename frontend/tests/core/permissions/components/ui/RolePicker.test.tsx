import { describe, it, expect, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { RolePicker } from "@/core/permissions/components/ui/RolePicker";
import type { RoleResponse } from "@/core/permissions/types";

const COURSE_AUTHOR: RoleResponse = {
  id: 5,
  name: "course_author",
  description: "Writes and edits courses",
  permissions: ["plugin.use", "drive.read"],
  is_builtin: false,
  is_default: false,
  user_count: 0,
  group_count: 0,
  risks: [],
};

const ADMIN: RoleResponse = {
  ...COURSE_AUTHOR,
  id: 1,
  name: "admin",
  description: "Manages Sparkth",
  permissions: ["role.assign"],
  risks: ["delegates_access"],
};

/** The role search box. */
function getSearch() {
  return screen.getByRole("combobox", { name: "Find a role" });
}

describe("RolePicker", () => {
  it("opens the roles under the search, each with its permission count, risks and description", async () => {
    renderWithIntl(
      <RolePicker roles={[COURSE_AUTHOR, ADMIN]} selected={null} onChange={() => {}} />,
    );
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    await userEvent.click(getSearch());

    const admin = within(screen.getByRole("listbox", { name: "Matching roles" })).getByRole(
      "option",
      { name: /Admin/ },
    );
    expect(admin).toHaveTextContent("1 permission");
    expect(within(admin).queryByText("1", { selector: "strong" })).not.toBeInTheDocument();
    expect(admin).toHaveTextContent("Can give others access");
    expect(admin).toHaveTextContent("Manages Sparkth");
  });

  it("narrows the roles to those whose name or description contains the search", async () => {
    renderWithIntl(
      <RolePicker roles={[COURSE_AUTHOR, ADMIN]} selected={null} onChange={() => {}} />,
    );

    await userEvent.type(getSearch(), "COURSES");

    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      expect.stringContaining("Course author"),
    ]);
  });

  it("says when no role matches the search", async () => {
    renderWithIntl(<RolePicker roles={[COURSE_AUTHOR]} selected={null} onChange={() => {}} />);

    await userEvent.type(getSearch(), "zz");

    expect(screen.getByText("No role matches “zz”.")).toBeInTheDocument();
  });

  it("says when there are no roles at all", () => {
    renderWithIntl(<RolePicker roles={[]} selected={null} onChange={() => {}} />);

    expect(screen.getByText("No roles yet.")).toBeInTheDocument();
  });

  it("selects a role when clicked, and closes the list", async () => {
    const onChange = vi.fn();
    renderWithIntl(
      <RolePicker roles={[COURSE_AUTHOR, ADMIN]} selected={null} onChange={onChange} />,
    );

    await userEvent.click(getSearch());
    await userEvent.click(screen.getByRole("option", { name: /Admin/ }));

    expect(onChange).toHaveBeenCalledExactlyOnceWith(ADMIN);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("shows the selected role in full, with a link to its page in a new tab", () => {
    renderWithIntl(
      <RolePicker roles={[COURSE_AUTHOR, ADMIN]} selected={ADMIN} onChange={() => {}} />,
    );

    const selected = screen.getByRole("region", { name: "Selected role" });
    expect(selected).toHaveTextContent("Admin");
    expect(selected).toHaveTextContent("1 permission");
    expect(selected).toHaveTextContent("Can give others access");
    expect(selected).toHaveTextContent("Manages Sparkth");
    const link = within(selected).getByRole("link", { name: "View role (opens in a new tab)" });
    expect(link).toHaveAttribute("href", "/dashboard/permissions/roles/role?id=1");
    expect(link).toHaveAttribute("target", "_blank");
  });
});
