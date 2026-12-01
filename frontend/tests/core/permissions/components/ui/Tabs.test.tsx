import { describe, it, expect } from "vitest";
import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Tabs } from "@/core/permissions/components/ui/Tabs";

const TABS = [
  { key: "permissions", label: "Permissions" },
  { key: "assignees", label: "Assignees" },
  { key: "history", label: "History" },
] as const;

function Example() {
  const [current, setCurrent] = useState<(typeof TABS)[number]["key"]>("permissions");
  return (
    <Tabs label="Role sections" tabs={TABS} current={current} onChange={setCurrent}>
      {`The ${current} panel`}
    </Tabs>
  );
}

describe("Tabs", () => {
  it("marks the open tab and names its panel after it", () => {
    render(<Example />);

    expect(screen.getByRole("tablist", { name: "Role sections" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Permissions" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("tab", { name: "Assignees" })).toHaveAttribute(
      "aria-selected",
      "false",
    );
    expect(screen.getByRole("tabpanel", { name: "Permissions" })).toHaveTextContent(
      "The permissions panel",
    );
  });

  it("opens the tab clicked", async () => {
    render(<Example />);

    await userEvent.click(screen.getByRole("tab", { name: "Assignees" }));

    expect(screen.getByRole("tab", { name: "Assignees" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel", { name: "Assignees" })).toHaveTextContent(
      "The assignees panel",
    );
  });

  it("is one stop for the Tab key, on the open tab", async () => {
    render(<Example />);

    await userEvent.tab();
    expect(screen.getByRole("tab", { name: "Permissions" })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("tab", { name: "Assignees" })).not.toHaveFocus();
  });

  it("opens and focuses the next tab on the right arrow, and the previous on the left", async () => {
    render(<Example />);
    await userEvent.tab();

    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Assignees" })).toHaveFocus();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("The assignees panel");

    await userEvent.keyboard("{ArrowLeft}");
    expect(screen.getByRole("tab", { name: "Permissions" })).toHaveFocus();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("The permissions panel");
  });

  it("wraps around from the first tab to the last", async () => {
    render(<Example />);
    await userEvent.tab();

    await userEvent.keyboard("{ArrowLeft}");

    expect(screen.getByRole("tab", { name: "History" })).toHaveFocus();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("The history panel");
  });
});
