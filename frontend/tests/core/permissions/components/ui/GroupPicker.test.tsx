import { describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { GroupPicker } from "@/core/permissions/components/ui/GroupPicker";
import type { GroupResponse } from "@/core/permissions/types";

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

/** The group search box. */
function getSearch() {
  return screen.getByRole("combobox", { name: "Find groups" });
}

describe("GroupPicker", () => {
  it("narrows the groups to those whose name or description contains the search", async () => {
    renderWithIntl(<GroupPicker groups={[CS_STAFF, MATH]} selected={[]} onChange={() => {}} />);

    await userEvent.type(getSearch(), "science");

    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "CS staffComputer science",
    ]);
  });

  it("adds each group picked, keeping the list open for the next", async () => {
    const onChange = vi.fn();
    renderWithIntl(<GroupPicker groups={[CS_STAFF, MATH]} selected={[]} onChange={onChange} />);

    await userEvent.click(screen.getByRole("button", { name: "Show all groups" }));
    await userEvent.click(screen.getByRole("option", { name: /Math instructors/ }));

    expect(onChange).toHaveBeenCalledWith([MATH]);
    expect(screen.getByRole("listbox", { name: "Matching groups" })).toBeInTheDocument();
  });

  it("marks a group already added, and lists the groups added", async () => {
    renderWithIntl(
      <GroupPicker groups={[CS_STAFF, MATH]} selected={[CS_STAFF]} onChange={() => {}} />,
    );

    await userEvent.click(getSearch());

    const added = screen.getByRole("option", { name: /CS staff/ });
    expect(added).toHaveAttribute("aria-selected", "true");
    expect(added).toHaveTextContent("Added");
    expect(screen.getByRole("list", { name: "Selected groups" })).toHaveTextContent("CS staff");
  });

  it("takes a group off the list, moving focus to the search", async () => {
    const onChange = vi.fn();
    renderWithIntl(
      <GroupPicker groups={[CS_STAFF, MATH]} selected={[CS_STAFF, MATH]} onChange={onChange} />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Remove CS staff from the list" }));

    expect(onChange).toHaveBeenCalledWith([MATH]);
    expect(getSearch()).toHaveFocus();
  });

  it("says when no group matches the search", async () => {
    renderWithIntl(<GroupPicker groups={[CS_STAFF]} selected={[]} onChange={() => {}} />);

    await userEvent.type(getSearch(), "zz");

    expect(screen.getByRole("status")).toHaveTextContent("No group matches “zz”.");
  });

  it("says when there are no groups at all", () => {
    renderWithIntl(<GroupPicker groups={[]} selected={[]} onChange={() => {}} />);

    expect(screen.getByText("No groups yet.")).toBeInTheDocument();
  });

  it("stops offering groups once 100 are added, and says why", async () => {
    const hundred = Array.from({ length: 100 }, (_, index) => ({ ...MATH, id: 1000 + index }));
    renderWithIntl(<GroupPicker groups={[CS_STAFF]} selected={hundred} onChange={() => {}} />);

    await userEvent.type(getSearch(), "cs");

    expect(screen.getByRole("status")).toHaveTextContent(
      "You've added 100 groups, the most one assignment can take.",
    );
    expect(screen.queryByRole("option")).not.toBeInTheDocument();
  });
});
