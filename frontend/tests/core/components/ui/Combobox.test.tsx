import { describe, it, expect, vi, afterEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { Combobox } from "@/core/components/ui/Combobox";

const FRUITS = ["Apple", "Banana", "Cherry"];

/** A fruit combobox that lists the fruits containing its search text. */
function FruitCombobox({
  onChoose = () => {},
  multiple,
  isSelected,
  selectedLabel,
}: {
  onChoose?: (fruit: string) => void;
  multiple?: boolean;
  isSelected?: (fruit: string) => boolean;
  selectedLabel?: string;
}) {
  const [search, setSearch] = useState("");
  return (
    <>
      <input aria-label="Elsewhere" />
      <Combobox
        label="Find a fruit"
        listLabel="Matching fruits"
        placeholder="Search fruits"
        search={search}
        onSearchChange={setSearch}
        options={FRUITS.filter((fruit) =>
          fruit.toLowerCase().includes(search.trim().toLowerCase()),
        )}
        getOptionKey={(fruit) => fruit}
        renderOption={(fruit) => fruit}
        onChoose={onChoose}
        isOptionSelected={isSelected}
        selectedLabel={selectedLabel}
        multiple={multiple}
        showAllLabel="Show all fruits"
        description="Pick the one you like."
        emptyMessage={`No fruit matches “${search.trim()}”.`}
      />
    </>
  );
}

/** The fruit search box. */
function getSearch() {
  return screen.getByRole("combobox", { name: "Find a fruit" });
}

describe("Combobox", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("lists the options when the search box is focused, and closes the list when focus leaves", async () => {
    render(<FruitCombobox />);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    await userEvent.click(getSearch());
    expect(getSearch()).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("listbox", { name: "Matching fruits" })).toBeInTheDocument();
    expect(screen.getAllByRole("option")).toHaveLength(3);
    await userEvent.click(screen.getByRole("textbox", { name: "Elsewhere" }));

    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(getSearch()).toHaveAttribute("aria-expanded", "false");
  });

  it("reads the description with the search box", () => {
    render(<FruitCombobox />);

    expect(getSearch()).toHaveAccessibleDescription("Pick the one you like.");
  });

  it("chooses a clicked option and closes the list", async () => {
    const onChoose = vi.fn();
    render(<FruitCombobox onChoose={onChoose} />);

    await userEvent.type(getSearch(), "an");
    await userEvent.click(screen.getByRole("option", { name: "Banana" }));

    expect(onChoose).toHaveBeenCalledWith("Banana");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("keeps the list open and the focus in the search box when several can be chosen", async () => {
    const onChoose = vi.fn();
    render(<FruitCombobox onChoose={onChoose} multiple />);

    await userEvent.click(getSearch());
    await userEvent.click(screen.getByRole("option", { name: "Apple" }));

    expect(onChoose).toHaveBeenCalledWith("Apple");
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    expect(getSearch()).toHaveFocus();
  });

  it("moves the highlight with the arrow keys and chooses it with Enter", async () => {
    const onChoose = vi.fn();
    render(<FruitCombobox onChoose={onChoose} />);
    await userEvent.click(getSearch());

    await userEvent.keyboard("{ArrowDown}{ArrowDown}");
    expect(getSearch()).toHaveAttribute(
      "aria-activedescendant",
      screen.getByRole("option", { name: "Banana" }).id,
    );
    await userEvent.keyboard("{Enter}");

    expect(onChoose).toHaveBeenCalledWith("Banana");
  });

  it("highlights the last option on ArrowUp when none is highlighted", async () => {
    render(<FruitCombobox />);
    await userEvent.click(getSearch());

    await userEvent.keyboard("{ArrowUp}");

    expect(getSearch()).toHaveAttribute(
      "aria-activedescendant",
      screen.getByRole("option", { name: "Cherry" }).id,
    );
  });

  it("scrolls the highlighted option into view", async () => {
    const scrollIntoView = vi.spyOn(Element.prototype, "scrollIntoView");
    render(<FruitCombobox />);
    await userEvent.click(getSearch());

    await userEvent.keyboard("{ArrowDown}");

    expect(scrollIntoView).toHaveBeenCalledWith({ block: "nearest" });
    expect(scrollIntoView.mock.contexts.at(-1)).toBe(screen.getByRole("option", { name: "Apple" }));
  });

  it.each(["ArrowDown", "ArrowUp"])("opens a closed list with %s", async (key) => {
    render(<FruitCombobox />);
    await userEvent.click(getSearch());
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    await userEvent.keyboard(`{${key}}`);

    expect(screen.getByRole("listbox")).toBeInTheDocument();
  });

  it("closes the list on Escape and keeps what was typed", async () => {
    render(<FruitCombobox />);
    await userEvent.type(getSearch(), "an");

    // The browser clears a search box on an Escape it is left to handle.
    expect(fireEvent.keyDown(getSearch(), { key: "Escape" })).toBe(false);

    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(getSearch()).toHaveValue("an");
  });

  it("opens the list again when the search box is clicked after Escape", async () => {
    render(<FruitCombobox />);
    await userEvent.click(getSearch());
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    await userEvent.click(getSearch());

    expect(screen.getByRole("listbox", { name: "Matching fruits" })).toBeInTheDocument();
  });

  it("opens the list again when the search box is clicked after a choice", async () => {
    render(<FruitCombobox />);
    await userEvent.click(getSearch());
    await userEvent.click(screen.getByRole("option", { name: "Banana" }));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    await userEvent.click(getSearch());

    expect(screen.getByRole("listbox", { name: "Matching fruits" })).toBeInTheDocument();
  });

  it("marks the options already chosen as selected, and never chooses them again", async () => {
    const onChoose = vi.fn();
    render(<FruitCombobox onChoose={onChoose} isSelected={(fruit) => fruit === "Apple"} />);
    await userEvent.click(getSearch());

    const apple = screen.getByRole("option", { name: "Apple" });
    expect(apple).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("option", { name: "Banana" })).toHaveAttribute(
      "aria-selected",
      "false",
    );
    await userEvent.click(apple);
    await userEvent.keyboard("{ArrowDown}{Enter}");

    expect(onChoose).not.toHaveBeenCalled();
  });

  it("labels the options already chosen, and no other", async () => {
    render(<FruitCombobox isSelected={(fruit) => fruit === "Apple"} selectedLabel="Added" />);
    await userEvent.click(getSearch());

    expect(screen.getByRole("option", { name: /Apple/ })).toHaveTextContent("Added");
    expect(screen.getByRole("option", { name: /Banana/ })).not.toHaveTextContent("Added");
  });

  it("tells screen readers that several can be chosen", async () => {
    render(<FruitCombobox multiple />);

    await userEvent.click(getSearch());

    expect(screen.getByRole("listbox")).toHaveAttribute("aria-multiselectable", "true");
  });

  it("lists every option from its show-all button, clearing the search, and hides them again", async () => {
    render(<FruitCombobox />);
    await userEvent.type(getSearch(), "an");
    await userEvent.click(screen.getByRole("textbox", { name: "Elsewhere" }));

    await userEvent.click(screen.getByRole("button", { name: "Show all fruits" }));
    expect(getSearch()).toHaveFocus();
    expect(getSearch()).toHaveValue("");
    expect(screen.getAllByRole("option")).toHaveLength(3);
    await userEvent.click(screen.getByRole("button", { name: "Show all fruits" }));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show all fruits" }));

    expect(screen.getAllByRole("option")).toHaveLength(3);
  });

  it("shows every option, not just the matching ones, when clicked while typing", async () => {
    render(<FruitCombobox />);
    await userEvent.type(getSearch(), "an");
    expect(screen.getAllByRole("option")).toHaveLength(1);

    const showAll = screen.getByRole("button", { name: "Show all fruits" });
    await userEvent.click(showAll);

    expect(getSearch()).toHaveValue("");
    expect(screen.getAllByRole("option")).toHaveLength(3);
    expect(showAll).toHaveAttribute("aria-expanded", "true");
    expect(showAll).toHaveAttribute("aria-controls", screen.getByRole("listbox").id);
  });

  it("says when nothing matches the search, and not before anything is typed", async () => {
    render(<FruitCombobox />);
    await userEvent.click(getSearch());
    expect(screen.getByRole("status")).toBeEmptyDOMElement();

    await userEvent.type(getSearch(), "zz");

    expect(screen.getByRole("status")).toHaveTextContent("No fruit matches “zz”.");
  });
});
