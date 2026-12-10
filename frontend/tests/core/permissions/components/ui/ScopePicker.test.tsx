import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { renderWithIntl } from "@/tests/intl";
import { ScopePicker } from "@/core/permissions/components/ui/ScopePicker";
import type { GroupResponse, RoleResponse, Scope } from "@/core/permissions/types";
import type { PluginState } from "@/core/plugins/types";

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

/** A plugin named `pluginName`, shown as `displayName`. */
function plugin(pluginName: string, displayName: string): PluginState {
  return {
    plugin_name: pluginName,
    enabled: true,
    system_enabled: true,
    config: {},
    config_schema: {},
    is_core: true,
    display: { display_name: displayName, description: "", icon: null },
    sidebar: null,
    has_frontend: true,
    masked_secrets: {},
    secrets_set: [],
  };
}
const PLUGINS = [plugin("openedx", "Open edX"), plugin("compose", "Compose")];

/** A scope picker that keeps its own choice and reports every change to `onChange`. */
function Picker({
  scopes = ["global", "group", "plugin", "role", "user", "whitelist"],
  plugins = PLUGINS,
  onChange = () => {},
}: {
  scopes?: string[];
  plugins?: PluginState[] | null;
  onChange?: (scope: Scope) => void;
}) {
  const [choice, setChoice] = useState<Scope | null>(null);
  return (
    <ScopePicker
      scopes={scopes}
      roles={[COURSE_AUTHOR]}
      groups={[CS_STAFF, MATH]}
      plugins={plugins}
      value={choice}
      onChange={(next) => {
        setChoice(next);
        onChange(next);
      }}
    />
  );
}

describe("ScopePicker", () => {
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

  it("offers the scopes it is given in their order, leaving out one it cannot ask the object of", () => {
    renderWithIntl(<Picker scopes={["whitelist", "conversation", "group", "user"]} />);

    const scopes = screen.getAllByRole("radio");
    expect(scopes.map((scope) => scope.closest("label")?.textContent)).toEqual([
      "Registration whitelistWho may sign up to Sparkth.",
      "GroupManage a single group and its members.",
      "UserOnly what belongs to that user, such as their conversations.",
    ]);
  });

  it("says so when it can offer none of the scopes it is given", () => {
    renderWithIntl(<Picker scopes={["conversation"]} />);

    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(
      screen.getByText("This role can't be given at any scope offered here."),
    ).toBeInTheDocument();
  });

  it("says so when it is given no scope", () => {
    renderWithIntl(<Picker scopes={[]} />);

    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(
      screen.getByText("This role can't be given at any scope offered here."),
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

  it("asks which plugin for one plugin, by the name it is shown with", async () => {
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

  it("says the plugins could not be loaded instead of asking which one", async () => {
    renderWithIntl(<Picker plugins={null} />);

    await userEvent.click(screen.getByRole("radio", { name: /^Plugin/ }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Couldn't load the plugins. Try again later.",
    );
    expect(screen.queryByRole("combobox", { name: "Which plugin" })).not.toBeInTheDocument();
  });

  it("says when no plugin matches the search", async () => {
    renderWithIntl(<Picker />);
    await userEvent.click(screen.getByRole("radio", { name: /^Plugin/ }));

    await userEvent.type(screen.getByRole("combobox", { name: "Which plugin" }), "zz");

    expect(screen.getByRole("status")).toHaveTextContent("No plugin matches “zz”.");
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
