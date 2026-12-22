import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { renderWithIntl } from "@/tests/intl";
import { ScopePicker } from "@/core/permissions/components/ui/ScopePicker";
import { getObjectsByScope } from "@/core/permissions/scopes";
import type { GroupResponse, RoleResponse, Scope, ScopeObject } from "@/core/permissions/types";
import type { ScopeName } from "@/lib/permissions/names";
import { PLUGIN_PERMISSION_SCOPES } from "@/lib/permissions/slots";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const listUsers = vi.hoisted(() => vi.fn());
vi.mock("@/core/users/client", () => ({ listUsers }));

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
const PLUGINS: ScopeObject[] = [
  { id: "openedx", name: "Open edX" },
  { id: "compose", name: "Compose" },
];

/** A scope picker that keeps its own choice and reports every change to `onChange`. */
function Picker({
  scopes = ["global", "group", "plugin", "role", "user", "whitelist"],
  onChange = () => {},
}: {
  scopes?: ScopeName[];
  onChange?: (scope: Scope) => void;
}) {
  const [choice, setChoice] = useState<Scope | null>(null);
  return (
    <ScopePicker
      scopes={scopes}
      objects={{ ...getObjectsByScope([CS_STAFF, MATH], [COURSE_AUTHOR], null), plugin: PLUGINS }}
      value={choice}
      onChange={(next) => {
        setChoice(next);
        onChange(next);
      }}
    />
  );
}

describe("ScopePicker", () => {
  afterEach(() => {
    PLUGIN_PERMISSION_SCOPES.clear();
  });

  beforeEach(() => {
    listUsers.mockReset();
  });

  it("offers each scope with what it covers, with none chosen", () => {
    renderWithIntl(<Picker />);

    const scopes = screen.getAllByRole("radio");
    expect(scopes.map((scope) => scope.closest("label")?.textContent)).toEqual([
      "Whole platformEverywhere, including everything listed here.",
      "GroupManage a single group and its members.",
      "PluginOnly inside a single plugin.",
      "RoleManage a single role and who has it.",
      "UserOnly what belongs to that user, such as their conversations.",
      "Registration whitelistWho may sign up to Sparkth.",
    ]);
    scopes.forEach((scope) => expect(scope).not.toBeChecked());
  });

  it("offers every scope it is given in their order, a plugin's by its name with a capital letter", () => {
    renderWithIntl(<Picker scopes={["whitelist", "conversation", "group", "user"]} />);

    const scopes = screen.getAllByRole("radio");
    expect(scopes.map((scope) => scope.closest("label")?.textContent)).toEqual([
      "Registration whitelistWho may sign up to Sparkth.",
      "Conversation",
      "GroupManage a single group and its members.",
      "UserOnly what belongs to that user, such as their conversations.",
    ]);
  });

  it("says so when it is given no scope", () => {
    renderWithIntl(<Picker scopes={[]} />);

    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "This role has no permissions yet, so it can't be given anywhere. Add permissions to it first.",
      ),
    ).toBeInTheDocument();
  });

  it("chooses the whole platform, and warns that it applies everywhere", async () => {
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);

    await userEvent.click(screen.getByRole("radio", { name: /Whole platform/ }));

    expect(onChange).toHaveBeenLastCalledWith({ name: "global", object: null });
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

    expect(onChange).toHaveBeenLastCalledWith({ name: "whitelist", object: null });
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  it("chooses a scope whose objects it does not list, with no search", async () => {
    const onChange = vi.fn();
    renderWithIntl(<Picker scopes={["global", "conversation"]} onChange={onChange} />);

    await userEvent.click(screen.getByRole("radio", { name: "Conversation" }));

    expect(onChange).toHaveBeenLastCalledWith({ name: "conversation", object: null });
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("chooses an object of a plugin's scope, picked from its owner's", async () => {
    listUsers.mockResolvedValue([
      { id: 17, name: "Sara Ahmed", username: "sara", email: "sara@example.com" },
    ]);
    const listObjects = vi.fn().mockResolvedValue([{ id: "abc", name: "Week 1 quiz" }]);
    PLUGIN_PERMISSION_SCOPES.set("compose", [
      {
        name: "conversation",
        useObjectLabel: () => "Which conversation",
        parent: "user",
        listObjects,
      },
    ]);
    const onChange = vi.fn();
    renderWithIntl(<Picker scopes={["global", "conversation"]} onChange={onChange} />);

    await userEvent.click(screen.getByRole("radio", { name: "Conversation" }));
    await userEvent.type(screen.getByRole("combobox", { name: "Which user" }), "sa");
    await userEvent.click(await screen.findByRole("option", { name: /Sara Ahmed/ }));
    await userEvent.click(await screen.findByRole("combobox", { name: "Which conversation" }));
    await userEvent.click(screen.getByRole("option", { name: "Week 1 quiz" }));

    expect(listObjects).toHaveBeenCalledWith("test-token", "17");
    expect(onChange).toHaveBeenLastCalledWith({
      name: "conversation",
      object: { id: "abc", name: "Week 1 quiz" },
      parent: { id: "17", name: "Sara Ahmed" },
    });
  });

  it("shows the owner and object of a plugin's scope chosen earlier", async () => {
    const listObjects = vi.fn().mockResolvedValue([{ id: "abc", name: "Week 1 quiz" }]);
    PLUGIN_PERMISSION_SCOPES.set("compose", [
      {
        name: "conversation",
        useObjectLabel: () => "Which conversation",
        parent: "user",
        listObjects,
      },
    ]);
    const chosen: Scope = {
      name: "conversation",
      object: { id: "abc", name: "Week 1 quiz" },
      parent: { id: "17", name: "Sara Ahmed" },
    };

    renderWithIntl(
      <ScopePicker scopes={["conversation"]} objects={{}} value={chosen} onChange={vi.fn()} />,
    );

    expect(screen.getByRole("combobox", { name: "Which user" })).toHaveValue("Sara Ahmed");
    expect(await screen.findByRole("combobox", { name: "Which conversation" })).toHaveValue(
      "Week 1 quiz",
    );
  });

  it("describes a plugin's scope with what the plugin registered", () => {
    PLUGIN_PERMISSION_SCOPES.set("compose", [
      {
        name: "conversation",
        useObjectLabel: () => "Which conversation",
        parent: "user",
        description: () => "Only a single conversation.",
        listObjects: vi.fn(),
      },
    ]);
    renderWithIntl(<Picker scopes={["conversation"]} />);

    expect(screen.getByRole("radio").closest("label")).toHaveTextContent(
      "ConversationOnly a single conversation.",
    );
  });

  it("asks which group for one group, and chooses the group picked", async () => {
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);

    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));
    expect(onChange).toHaveBeenLastCalledWith({ name: "group", object: null });
    await userEvent.click(screen.getByRole("combobox", { name: "Which group" }));
    await userEvent.click(screen.getByRole("option", { name: "Math instructors" }));

    expect(onChange).toHaveBeenLastCalledWith({
      name: "group",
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
      name: "role",
      object: { id: "5", name: "Course author" },
    });
  });

  it("asks which plugin for one plugin, and chooses the plugin picked", async () => {
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);

    await userEvent.click(screen.getByRole("radio", { name: /^Plugin/ }));
    await userEvent.click(screen.getByRole("button", { name: "Show all plugins" }));
    expect(screen.getByRole("listbox", { name: "Matching plugins" }).textContent).toBe(
      "Open edXCompose",
    );
    await userEvent.click(screen.getByRole("option", { name: "Open edX" }));

    expect(onChange).toHaveBeenLastCalledWith({
      name: "plugin",
      object: { id: "openedx", name: "Open edX" },
    });
  });

  it("forgets the group picked once the search changes", async () => {
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);
    await userEvent.click(screen.getByRole("radio", { name: /^Group/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Which group" }));
    await userEvent.click(screen.getByRole("option", { name: "CS staff" }));

    await userEvent.type(screen.getByRole("combobox", { name: "Which group" }), "x");

    expect(onChange).toHaveBeenLastCalledWith({ name: "group", object: null });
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

  it("says when no plugin matches the search", async () => {
    renderWithIntl(<Picker />);
    await userEvent.click(screen.getByRole("radio", { name: /^Plugin/ }));

    await userEvent.type(screen.getByRole("combobox", { name: "Which plugin" }), "zz");

    expect(screen.getByRole("status")).toHaveTextContent("No plugin matches “zz”.");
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
    await userEvent.click(screen.getByRole("radio", { name: /^Plugin/ }));

    await userEvent.keyboard("{ArrowRight}");

    expect(screen.getByRole("radio", { name: /^Role/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /^Role/ })).toHaveFocus();
  });

  it("asks which user for one user's records, searching the users by name", async () => {
    listUsers.mockResolvedValue([
      { id: 17, name: "Sara Ahmed", username: "sara", email: "sara@example.com" },
    ]);
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);

    await userEvent.click(screen.getByRole("radio", { name: /^User/ }));
    const search = screen.getByRole("combobox", { name: "Which user" });
    expect(search).toHaveAccessibleDescription("Type at least 2 letters, then pick one user.");
    await userEvent.type(search, "sa");
    await userEvent.click(await screen.findByRole("option", { name: /Sara Ahmed/ }));

    expect(onChange).toHaveBeenLastCalledWith({
      name: "user",
      object: { id: "17", name: "Sara Ahmed" },
    });
    expect(search).toHaveValue("Sara Ahmed");
  });

  it("says when no user matches the search", async () => {
    listUsers.mockResolvedValue([]);
    renderWithIntl(<Picker />);
    await userEvent.click(screen.getByRole("radio", { name: /^User/ }));

    await userEvent.type(screen.getByRole("combobox", { name: "Which user" }), "zz");

    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent(/^No user matches “zz”\.$/),
    );
  });

  it("does not search again for the user chosen", async () => {
    listUsers.mockResolvedValueOnce([
      { id: 17, name: "Sara Ahmed", username: "sara", email: "sara@example.com" },
    ]);
    renderWithIntl(<Picker />);
    await userEvent.click(screen.getByRole("radio", { name: /^User/ }));
    await userEvent.type(screen.getByRole("combobox", { name: "Which user" }), "sa");
    await userEvent.click(await screen.findByRole("option", { name: /Sara Ahmed/ }));
    listUsers.mockRejectedValue(new Error("boom"));

    await new Promise((resolve) => setTimeout(resolve, 400));

    expect(listUsers).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Which user" })).toHaveValue("Sara Ahmed");
  });
});
