import { describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { SelectedList } from "@/core/permissions/components/ui/SelectedList";

const PICKED = [
  { id: 1, name: "Sara Ahmed" },
  { id: 2, name: "Omar Farooq" },
];

describe("SelectedList", () => {
  it("lists what was picked under how many there are", () => {
    renderWithIntl(<SelectedList label="Selected users" items={PICKED} onUnselect={() => {}} />);

    expect(screen.getByText("Selected (2)")).toBeInTheDocument();
    const items = within(screen.getByRole("list", { name: "Selected users" })).getAllByRole(
      "listitem",
    );
    expect(items.map((item) => item.textContent)).toEqual(["Sara Ahmed", "Omar Farooq"]);
  });

  it("takes one off the list with its own button", async () => {
    const onUnselect = vi.fn();
    renderWithIntl(<SelectedList label="Selected users" items={PICKED} onUnselect={onUnselect} />);

    await userEvent.click(screen.getByRole("button", { name: "Take Omar Farooq off the list" }));

    expect(onUnselect).toHaveBeenCalledWith(PICKED[1]);
  });

  it("shows nothing until something is picked", () => {
    const { container } = renderWithIntl(
      <SelectedList label="Selected users" items={[]} onUnselect={() => {}} />,
    );

    expect(container).toBeEmptyDOMElement();
  });
});
