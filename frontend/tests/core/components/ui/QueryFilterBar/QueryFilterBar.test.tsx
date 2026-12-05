import { createRef, useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi } from "vitest";

import { QueryFilterBar } from "@/core/components/ui/QueryFilterBar/QueryFilterBar";
import type { QueryQualifier } from "@/core/components/ui/QueryFilterBar/queryFilter";

const QUALIFIERS: QueryQualifier[] = [
  {
    key: "is",
    description: "Status",
    values: [
      { value: "enabled", description: "On" },
      { value: "disabled", description: "Off" },
      { value: "blocked", description: "Admin off" },
    ],
  },
  { key: "has", description: "Feature", values: [{ value: "config", description: "Has config" }] },
];

function Harness({
  onChange,
  resultCount,
}: {
  onChange: (value: string) => void;
  resultCount?: number;
}) {
  const [value, setValue] = useState("");
  return (
    <QueryFilterBar
      value={value}
      onChange={(next) => {
        onChange(next);
        setValue(next);
      }}
      qualifiers={QUALIFIERS}
      label="Filter"
      clearLabel="Clear"
      suggestionsLabel="Suggestions"
      resultCount={resultCount}
    />
  );
}

function setup(resultCount?: number) {
  const user = userEvent.setup();
  const onChange = vi.fn();
  render(<Harness onChange={onChange} resultCount={resultCount} />);
  return { user, onChange, input: screen.getByRole("combobox", { name: "Filter" }) };
}

function tokens(): string[] {
  return screen.getAllByRole("option").map((option) => option.firstChild?.textContent ?? "");
}

describe("QueryFilterBar", () => {
  it("gives the caller its input through inputRef", () => {
    const inputRef = createRef<HTMLInputElement>();
    render(
      <QueryFilterBar
        value=""
        onChange={vi.fn()}
        qualifiers={QUALIFIERS}
        label="Filter"
        clearLabel="Clear"
        suggestionsLabel="Suggestions"
        inputRef={inputRef}
      />,
    );

    expect(inputRef.current).toBe(screen.getByRole("combobox", { name: "Filter" }));
  });

  it("suggests every key on focus", async () => {
    const { user, input } = setup();
    await user.click(input);

    expect(screen.getByRole("listbox", { name: "Suggestions" })).toBeInTheDocument();
    expect(tokens()).toEqual(["is:", "has:"]);
  });

  it("suggests a key's values once it is typed", async () => {
    const { user, input } = setup();
    await user.type(input, "is:");

    expect(tokens()).toEqual(["is:enabled", "is:disabled", "is:blocked"]);
  });

  it("narrows values by what is typed", async () => {
    const { user, input } = setup();
    await user.type(input, "is:d");

    expect(tokens()).toEqual(["is:disabled"]);
  });

  it("inserts a key and keeps the list open", async () => {
    const { user, input } = setup();
    await user.click(input);
    await user.keyboard("{ArrowDown}{Enter}");

    expect(input).toHaveValue("is:");
    expect(tokens()).toEqual(["is:enabled", "is:disabled", "is:blocked"]);
  });

  it("inserts the active value with Enter and closes", async () => {
    const { user, input } = setup();
    await user.type(input, "is:");
    await user.keyboard("{ArrowDown}{Enter}");

    expect(input).toHaveValue("is:enabled ");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("inserts the active value with Tab", async () => {
    const { user, input } = setup();
    await user.type(input, "is:");
    await user.keyboard("{ArrowDown}{Tab}");

    expect(input).toHaveValue("is:enabled ");
    expect(input).toHaveFocus();
  });

  it("lets Tab move on when no option is active", async () => {
    const { user, input } = setup();
    await user.type(input, "zz");
    await user.keyboard("{Tab}");

    expect(input).not.toHaveFocus();
  });

  it("inserts a clicked option and keeps focus", async () => {
    const { user, input } = setup();
    await user.type(input, "is:");
    await user.click(screen.getAllByRole("option")[2]);

    expect(input).toHaveValue("is:blocked ");
    expect(input).toHaveFocus();
  });

  it("rewrites only the word at the caret", async () => {
    const { user, input } = setup();
    await user.type(input, "is:d canvas");
    await user.keyboard("{ArrowLeft>7/}{ArrowDown}{Enter}");

    expect(input).toHaveValue("is:disabled canvas");
  });

  it("keeps the caret in place when a chosen suggestion changes nothing", async () => {
    const { user, input } = setup();
    await user.type(input, "is:enabled canvas");
    await user.keyboard("{ArrowLeft>7/}");
    await user.click(screen.getAllByRole("option")[0]);
    await user.keyboard("{End}xy");

    expect(input).toHaveValue("is:enabled canvasxy");
  });

  it("reports no change when a chosen suggestion leaves the text as it is", async () => {
    const { user, onChange, input } = setup();
    await user.type(input, "is:enabled canvas");
    await user.keyboard("{ArrowLeft>7/}");
    onChange.mockClear();
    await user.click(screen.getAllByRole("option")[0]);

    expect(onChange).not.toHaveBeenCalled();
  });

  it("closes the list on Escape and keeps the text", async () => {
    const { user, input } = setup();
    await user.type(input, "is:");
    await user.keyboard("{Escape}");

    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(input).toHaveValue("is:");
    expect(input).toHaveAttribute("aria-expanded", "false");
  });

  it("points aria-activedescendant at the active option", async () => {
    const { user, input } = setup();
    await user.type(input, "is:");
    await user.keyboard("{ArrowDown}");

    const options = screen.getAllByRole("option");
    expect(input).toHaveAttribute("aria-expanded", "true");
    expect(input).toHaveAttribute("aria-activedescendant", options[0].id);
    expect(options[0]).toHaveAttribute("aria-selected", "true");
  });

  it("wraps from the first option to the last", async () => {
    const { user, input } = setup();
    await user.type(input, "is:");
    await user.keyboard("{ArrowUp}");

    expect(screen.getAllByRole("option")[2]).toHaveAttribute("aria-selected", "true");
  });

  it("clears the text and keeps focus", async () => {
    const { user, input } = setup();
    await user.type(input, "is:");
    await user.click(screen.getByRole("button", { name: "Clear" }));

    expect(input).toHaveValue("");
    expect(input).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Clear" })).not.toBeInTheDocument();
  });

  it("shows the result count just before the clear button", async () => {
    const { user, input } = setup(3);
    await user.type(input, "is:");

    const count = screen.getByText("3");
    const clear = screen.getByRole("button", { name: "Clear" });
    expect(count.compareDocumentPosition(clear) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("shows no result count while the text is empty", () => {
    setup(3);

    expect(screen.queryByText("3")).not.toBeInTheDocument();
  });
});
