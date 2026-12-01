import { describe, it, expect } from "vitest";
import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/core/components/ui/Tabs";

const TABS = [
  { value: "permissions", label: "Permissions" },
  { value: "assignees", label: "Assignees" },
  { value: "history", label: "History" },
] as const;

function Example() {
  const [open, setOpen] = useState<(typeof TABS)[number]["value"]>("permissions");
  return (
    <Tabs value={open} onValueChange={setOpen}>
      <TabsList aria-label="Role sections">
        {TABS.map(({ value, label }) => (
          <TabsTrigger key={value} value={value}>
            {label}
          </TabsTrigger>
        ))}
      </TabsList>
      {TABS.map(({ value }) => (
        <TabsContent key={value} value={value}>{`The ${value} panel`}</TabsContent>
      ))}
    </Tabs>
  );
}

describe("Tabs", () => {
  it("marks the open tab and shows only its panel, named after it", () => {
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
    expect(screen.queryByText("The assignees panel")).not.toBeInTheDocument();
  });

  it("tells its owner which tab was clicked, and opens it", async () => {
    render(<Example />);

    await userEvent.click(screen.getByRole("tab", { name: "Assignees" }));

    expect(screen.getByRole("tab", { name: "Assignees" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel", { name: "Assignees" })).toHaveTextContent(
      "The assignees panel",
    );
  });

  it("styles the open tab apart from the others", async () => {
    render(<Example />);
    const permissions = screen.getByRole("tab", { name: "Permissions" });
    const assignees = screen.getByRole("tab", { name: "Assignees" });
    expect(permissions.className).not.toBe(assignees.className);
    const openClassName = permissions.className;

    await userEvent.click(assignees);

    expect(assignees.className).toBe(openClassName);
  });

  it("opens the neighbouring tab on the arrow keys, wrapping at the ends", async () => {
    render(<Example />);
    await userEvent.tab();
    expect(screen.getByRole("tab", { name: "Permissions" })).toHaveFocus();

    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Assignees" })).toHaveFocus();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("The assignees panel");

    await userEvent.keyboard("{ArrowLeft}{ArrowLeft}");
    expect(screen.getByRole("tab", { name: "History" })).toHaveFocus();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("The history panel");
  });
});
