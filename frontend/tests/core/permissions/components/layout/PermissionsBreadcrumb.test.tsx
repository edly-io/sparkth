import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";
import { PermissionsBreadcrumb } from "@/core/permissions/components/layout/PermissionsBreadcrumb";

describe("PermissionsBreadcrumb", () => {
  it("leads from the section through a linked page to the current one", () => {
    renderWithIntl(
      <PermissionsBreadcrumb
        parent={{ href: "/dashboard/permissions/roles", label: "Roles" }}
        current="Course author"
      />,
    );

    const breadcrumb = within(screen.getByRole("navigation", { name: "Breadcrumb" }));
    const [section, parent, current] = breadcrumb.getAllByRole("listitem");
    expect(section).toHaveTextContent("Access & permissions");
    expect(within(parent).getByRole("link", { name: "Roles" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/roles",
    );
    expect(current).toHaveTextContent("Course author");
    expect(current).toHaveAttribute("aria-current", "page");
  });
});
