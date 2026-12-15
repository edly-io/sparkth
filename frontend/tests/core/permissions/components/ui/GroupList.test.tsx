import { describe, it, expect } from "vitest";
import { screen, within } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";
import { GroupList } from "@/core/permissions/components/ui/GroupList";
import { getGroupPath } from "@/core/permissions/paths";
import type { GroupResponse } from "@/core/permissions/types";

const staff: GroupResponse = {
  id: 1,
  name: "CS staff",
  description: "Computer science instructors.",
  member_count: 12,
  role_count: 1,
};
const reviewers: GroupResponse = {
  id: 2,
  name: "Course reviewers",
  description: null,
  member_count: 1,
  role_count: 2,
};

describe("GroupList", () => {
  it("lists each group's name, description and counts in the order given", () => {
    renderWithIntl(<GroupList groups={[staff, reviewers]} />);

    const items = within(screen.getByRole("list", { name: "Groups" })).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("CS staff");
    expect(items[0]).toHaveTextContent("Computer science instructors.");
    expect(items[0]).toHaveTextContent("12 members · 1 role");
    expect(items[1]).toHaveTextContent("Course reviewers");
    expect(items[1]).toHaveTextContent("1 member · 2 roles");
  });

  it("shows a group avatar on each group", () => {
    renderWithIntl(<GroupList groups={[staff, reviewers]} />);

    for (const item of screen.getAllByRole("listitem")) {
      expect(item.querySelector("svg")).not.toBeNull();
    }
  });

  it("counts a group with no members or roles", () => {
    renderWithIntl(<GroupList groups={[{ ...reviewers, member_count: 0, role_count: 0 }]} />);

    expect(screen.getByRole("listitem")).toHaveTextContent("0 members · 0 roles");
  });

  it("links each group to its own page", () => {
    renderWithIntl(<GroupList groups={[staff, reviewers]} />);

    expect(screen.getByRole("link", { name: /CS staff/ })).toHaveAttribute("href", getGroupPath(1));
    expect(screen.getByRole("link", { name: /Course reviewers/ })).toHaveAttribute(
      "href",
      getGroupPath(2),
    );
  });

  it("marks no group when none is selected", () => {
    renderWithIntl(<GroupList groups={[staff, reviewers]} />);

    for (const link of screen.getAllByRole("link")) {
      expect(link).not.toHaveAttribute("aria-current");
    }
  });

  it("marks the selected group and leaves the descriptions out beside it", () => {
    renderWithIntl(<GroupList groups={[staff, reviewers]} selectedGroupId={1} />);

    expect(screen.getByRole("link", { name: /CS staff/ })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: /Course reviewers/ })).not.toHaveAttribute(
      "aria-current",
    );
    expect(screen.queryByText("Computer science instructors.")).not.toBeInTheDocument();
  });

  it("puts each group's counts under its name when a group is selected", () => {
    renderWithIntl(<GroupList groups={[staff, reviewers]} selectedGroupId={1} />);

    expect(screen.getByText("CS staff").parentElement).toHaveTextContent("12 members · 1 role");
    expect(screen.getByText("Course reviewers").parentElement).toHaveTextContent(
      "1 member · 2 roles",
    );
  });
});
