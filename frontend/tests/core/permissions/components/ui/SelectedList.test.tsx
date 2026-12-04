import { describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef } from "react";
import { renderWithIntl } from "@/tests/intl";
import { SelectedList } from "@/core/permissions/components/ui/SelectedList";

const ADDED = [
  { id: 1, name: "Sara Ahmed" },
  { id: 2, name: "Omar Farooq" },
];

describe("SelectedList", () => {
  it("lists what was added under how many there are", () => {
    renderWithIntl(
      <SelectedList
        label="Selected users"
        items={ADDED}
        onChange={() => {}}
        focusAfterRemove={createRef()}
      />,
    );

    expect(screen.getByText("Selected (2)")).toBeInTheDocument();
    const items = within(screen.getByRole("list", { name: "Selected users" })).getAllByRole(
      "listitem",
    );
    expect(items.map((item) => item.textContent)).toEqual(["Sara Ahmed", "Omar Farooq"]);
  });

  it("removes one with its own button, then moves focus back to the search", async () => {
    const onChange = vi.fn();
    const search = createRef<HTMLInputElement>();
    renderWithIntl(
      <>
        <input ref={search} aria-label="Search" />
        <SelectedList
          label="Selected users"
          items={ADDED}
          onChange={onChange}
          focusAfterRemove={search}
        />
      </>,
    );

    await userEvent.click(screen.getByRole("button", { name: "Remove Omar Farooq from the list" }));

    expect(onChange).toHaveBeenCalledWith([ADDED[0]]);
    expect(screen.getByRole("textbox", { name: "Search" })).toHaveFocus();
  });

  it("shows nothing until something is added", () => {
    const { container } = renderWithIntl(
      <SelectedList
        label="Selected users"
        items={[]}
        onChange={() => {}}
        focusAfterRemove={createRef()}
      />,
    );

    expect(container).toBeEmptyDOMElement();
  });
});
