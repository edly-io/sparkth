import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";
import { GroupHeader } from "@/core/permissions/components/ui/GroupHeader";
import { GROUPS_PATH } from "@/core/permissions/paths";
import type { GroupResponse } from "@/core/permissions/types";

const staff: GroupResponse = {
  id: 1,
  name: "CS staff",
  description: "Computer science instructors.",
  member_count: 12,
  role_count: 1,
};

describe("GroupHeader", () => {
  it("names the group in a heading, with its description", () => {
    renderWithIntl(<GroupHeader group={staff} />);

    expect(screen.getByRole("heading", { level: 2, name: "CS staff" })).toBeInTheDocument();
    expect(screen.getByText("Computer science instructors.")).toBeInTheDocument();
  });

  it("shows only the name when the group has no description", () => {
    renderWithIntl(<GroupHeader group={{ ...staff, description: null }} />);

    const heading = screen.getByRole("heading", { level: 2, name: "CS staff" });
    expect(heading.parentElement).toHaveTextContent(/^CS staff$/);
  });

  it("shows the group avatar at the large size", () => {
    const { container } = renderWithIntl(<GroupHeader group={staff} />);

    // The avatar is decorative, so it has no role to find it by; it is the header's only hidden span.
    expect(container.querySelector('span[aria-hidden="true"]')).toHaveClass("h-12", "w-12");
  });

  it("links back to all the groups", () => {
    renderWithIntl(<GroupHeader group={staff} />);

    const links = screen.getAllByRole("link", { name: "Show all groups" });
    expect(links).toHaveLength(2);
    for (const link of links) expect(link).toHaveAttribute("href", GROUPS_PATH);
  });
});
