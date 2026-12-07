import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { SidebarCategory } from "@/core/sidebar/components/ui/SidebarCategory/SidebarCategory";

function links(count: number) {
  return Array.from({ length: count }, (_, i) => (
    <a key={i} href={`/page-${i}`}>
      Page {i}
    </a>
  ));
}

describe("SidebarCategory", () => {
  it("starts expanded, showing its links", () => {
    render(<SidebarCategory label="Plugins">{links(2)}</SidebarCategory>);

    expect(screen.getByRole("button", { name: "Plugins" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByRole("link", { name: "Page 0" })).toBeInTheDocument();
  });

  it("hides its links when the heading is clicked, and shows them again on a second click", async () => {
    render(<SidebarCategory label="Plugins">{links(2)}</SidebarCategory>);
    const heading = screen.getByRole("button", { name: "Plugins" });

    await userEvent.click(heading);
    expect(heading).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: "Page 0" })).not.toBeInTheDocument();

    await userEvent.click(heading);
    expect(screen.getByRole("link", { name: "Page 0" })).toBeInTheDocument();
  });

  it("renders nothing when it has no links", () => {
    const { container } = render(<SidebarCategory label="Administration">{[]}</SidebarCategory>);

    expect(container).toBeEmptyDOMElement();
  });

  it("scrolls its links when it has more than five", () => {
    render(<SidebarCategory label="Plugins">{links(6)}</SidebarCategory>);

    expect(screen.getByRole("group", { name: "Plugins" })).toHaveClass("overflow-y-auto");
  });

  it("does not scroll five links or fewer", () => {
    render(<SidebarCategory label="Plugins">{links(5)}</SidebarCategory>);

    expect(screen.getByRole("group", { name: "Plugins" })).not.toHaveClass("overflow-y-auto");
  });

  it("shows its links without a heading while the sidebar is collapsed", () => {
    render(
      <SidebarCategory label="Plugins" isCollapsed>
        {links(2)}
      </SidebarCategory>,
    );

    expect(screen.queryByRole("button", { name: "Plugins" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Page 0" })).toBeInTheDocument();
  });
});
