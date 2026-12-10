import { describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { renderWithIntl } from "@/tests/intl";
import { ScopePicker } from "@/core/permissions/components/ui/ScopePicker";
import { SCOPES } from "@/core/permissions/constants";
import type { GroupResponse, RoleResponse, Scope, ScopeChoice } from "@/core/permissions/types";

const COURSE_AUTHOR: RoleResponse = {
  id: 5,
  name: "course_author",
  description: "Writes and edits courses",
  permissions: ["plugin.use"],
  is_builtin: false,
  is_default: false,
  user_count: 0,
  group_count: 0,
  risks: [],
};
const CS_STAFF: GroupResponse = {
  id: 3,
  name: "CS staff",
  description: "Computer science",
  member_count: 0,
  role_count: 0,
};
const MATH: GroupResponse = {
  id: 4,
  name: "Math instructors",
  description: null,
  member_count: 0,
  role_count: 0,
};

/** A scope picker that keeps its own choice and reports every change to `onChange`. */
function Picker({
  scopes = [...SCOPES],
  onChange = () => {},
}: {
  scopes?: Scope[];
  onChange?: (choice: ScopeChoice) => void;
}) {
  const [choice, setChoice] = useState<ScopeChoice | null>(null);
  return (
    <ScopePicker
      scopes={scopes}
      roles={[COURSE_AUTHOR]}
      groups={[CS_STAFF, MATH]}
      value={choice}
      onChange={(next) => {
        setChoice(next);
        onChange(next);
      }}
    />
  );
}

describe("ScopePicker", () => {
  it("offers each scope with what it covers, with none chosen", () => {
    renderWithIntl(<Picker />);

    const scopes = screen.getAllByRole("radio");
    expect(scopes.map((scope) => scope.closest("label")?.textContent)).toEqual([
      "GroupManage a single group and its members.",
      "RoleManage a single role and who has it.",
      "Registration whitelistWho may sign up to Sparkth.",
      "Whole platformEverywhere, including everything listed here.",
    ]);
    scopes.forEach((scope) => expect(scope).not.toBeChecked());
  });

  it("offers only the scopes it is given, in its own order", () => {
    renderWithIntl(<Picker scopes={["global", "user", "group"]} />);

    const scopes = screen.getAllByRole("radio");
    expect(scopes.map((scope) => scope.closest("label")?.textContent)).toEqual([
      "GroupManage a single group and its members.",
      "Whole platformEverywhere, including everything listed here.",
    ]);
  });

  it("says so when the role can be given at none of the scopes it shows", () => {
    renderWithIntl(<Picker scopes={["user"]} />);

    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(
      screen.getByText("This role can't be given at any scope offered here."),
    ).toBeInTheDocument();
  });

  it("chooses the whole platform, and warns that it applies everywhere", async () => {
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);

    await userEvent.click(screen.getByRole("radio", { name: /Whole platform/ }));

    expect(onChange).toHaveBeenLastCalledWith({ scope: "global", object: null });
    const wholePlatform = screen.getByRole("radio", { name: /Whole platform/ });
    expect(wholePlatform).toBeChecked();
    expect(screen.getByRole("note")).toHaveTextContent(
      "This applies everywhere in Sparkth, including every plugin and every user's records.",
    );
    expect(wholePlatform).toHaveAccessibleDescription(/This applies everywhere in Sparkth/);
  });

  it("chooses the registration whitelist, which names nothing more", async () => {
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);

    await userEvent.click(screen.getByRole("radio", { name: /Registration whitelist/ }));

    expect(onChange).toHaveBeenLastCalledWith({ scope: "whitelist", object: null });
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  it("asks which group for one group, and chooses the group picked", async () => {
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);

    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));
    expect(onChange).toHaveBeenLastCalledWith({ scope: "group", object: null });
    await userEvent.click(screen.getByRole("combobox", { name: "Which group" }));
    await userEvent.click(screen.getByRole("option", { name: "Math instructors" }));

    expect(onChange).toHaveBeenLastCalledWith({
      scope: "group",
      object: { id: "4", name: "Math instructors" },
    });
    expect(screen.getByRole("combobox", { name: "Which group" })).toHaveValue("Math instructors");
  });

  it("asks which role for one role, by its readable name", async () => {
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);

    await userEvent.click(screen.getByRole("radio", { name: /^Role/ }));
    await userEvent.type(screen.getByRole("combobox", { name: "Which role" }), "course");
    await userEvent.click(screen.getByRole("option", { name: "Course author" }));

    expect(onChange).toHaveBeenLastCalledWith({
      scope: "role",
      object: { id: "5", name: "Course author" },
    });
  });

  it("forgets the group picked once the search changes", async () => {
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);
    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Which group" }));
    await userEvent.click(screen.getByRole("option", { name: "CS staff" }));

    await userEvent.type(screen.getByRole("combobox", { name: "Which group" }), "x");

    expect(onChange).toHaveBeenLastCalledWith({ scope: "group", object: null });
  });

  it("starts the search again when another scope is chosen", async () => {
    renderWithIntl(<Picker />);
    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Which group" }));
    await userEvent.click(screen.getByRole("option", { name: "CS staff" }));

    await userEvent.click(screen.getByRole("radio", { name: /^Role/ }));

    expect(screen.getByRole("combobox", { name: "Which role" })).toHaveValue("");
  });

  it("says when no group matches the search", async () => {
    renderWithIntl(<Picker />);
    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));

    await userEvent.type(screen.getByRole("combobox", { name: "Which group" }), "zz");

    expect(screen.getByRole("status")).toHaveTextContent("No group matches “zz”.");
  });

  it("keeps the group picked when its scope is clicked again", async () => {
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);
    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Which group" }));
    await userEvent.click(screen.getByRole("option", { name: "CS staff" }));
    onChange.mockClear();

    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));

    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole("combobox", { name: "Which group" })).toHaveValue("CS staff");
  });

  it("moves between the scopes with the arrow keys", async () => {
    renderWithIntl(<Picker />);
    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));

    await userEvent.keyboard("{ArrowRight}");

    expect(screen.getByRole("radio", { name: /^Role/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /^Role/ })).toHaveFocus();
  });
});
