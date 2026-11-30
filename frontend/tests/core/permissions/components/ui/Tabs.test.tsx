import { describe, it, expect } from "vitest";
import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Tabs } from "@/core/permissions/components/ui/Tabs";

const TABS = [
  { key: "first", label: "First" },
  { key: "second", label: "Second" },
  { key: "third", label: "Third" },
] as const;

function Example() {
  const [current, setCurrent] = useState<(typeof TABS)[number]["key"]>("first");
  return (
    <Tabs label="Sections" tabs={TABS} current={current} onChange={setCurrent}>
      {`The ${current} panel`}
    </Tabs>
  );
}

describe("Tabs", () => {
  it("marks the open tab and names its panel after it", () => {
    render(<Example />);

    expect(screen.getByRole("tablist", { name: "Sections" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "First" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Second" })).toHaveAttribute("aria-selected", "false");
    expect(screen.getByRole("tabpanel", { name: "First" })).toHaveTextContent("The first panel");
  });

  it("opens the tab clicked", async () => {
    render(<Example />);

    await userEvent.click(screen.getByRole("tab", { name: "Second" }));

    expect(screen.getByRole("tab", { name: "Second" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel", { name: "Second" })).toHaveTextContent("The second panel");
  });

  it("is one stop for the Tab key, on the open tab", async () => {
    render(<Example />);

    await userEvent.tab();
    expect(screen.getByRole("tab", { name: "First" })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("tab", { name: "Second" })).not.toHaveFocus();
  });

  it("opens and focuses the next tab on the right arrow, and the previous on the left", async () => {
    render(<Example />);
    await userEvent.tab();

    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Second" })).toHaveFocus();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("The second panel");

    await userEvent.keyboard("{ArrowLeft}");
    expect(screen.getByRole("tab", { name: "First" })).toHaveFocus();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("The first panel");
  });

  it("wraps around from the first tab to the last", async () => {
    render(<Example />);
    await userEvent.tab();

    await userEvent.keyboard("{ArrowLeft}");

    expect(screen.getByRole("tab", { name: "Third" })).toHaveFocus();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("The third panel");
  });
});
