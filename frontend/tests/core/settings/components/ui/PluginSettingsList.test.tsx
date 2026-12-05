import type { ComponentType } from "react";
import { afterEach, describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { IntlTestProvider } from "@/lib/testing/intl";

import { PluginSettingsList } from "@/core/settings/components/ui/PluginSettingsList";
import { SettingsListItem } from "@/core/settings/components/ui/SettingsListItem";
import type { PluginState } from "@/core/plugins/types";
import {
  SETTINGS_ITEMS,
  type ConfigModalProps,
  type SettingsListItemProps,
} from "@/lib/settings/slots";
import { renderWithIntl } from "@/tests/intl";

const context = vi.hoisted(() => ({
  plugins: [] as PluginState[],
  enablePlugin: vi.fn(async () => {}),
  disablePlugin: vi.fn(async () => {}),
  updatePluginConfig: vi.fn(async () => {}),
  refreshPlugins: vi.fn(async () => {}),
}));

vi.mock("@/core/plugins/context", () => ({
  usePluginContext: () => context,
}));

function state(pluginName: string): PluginState {
  return {
    plugin_name: pluginName,
    enabled: true,
    system_enabled: true,
    config: {},
    config_schema: {},
    is_core: true,
    display: null,
    sidebar: null,
    has_frontend: false,
    secrets_set: [],
    masked_secrets: {},
  };
}

// A plugin whose backend config declares one field.
function configurable(pluginName: string): PluginState {
  return {
    ...state(pluginName),
    config_schema: { type: "object", properties: { limit: { title: "Limit", type: "integer" } } },
  };
}

function ExampleRow({ plugin, onEnable, onConfigure, configuring }: SettingsListItemProps) {
  return (
    <div>
      <p>Row for {plugin.plugin_name}</p>
      <button onClick={onEnable}>Enable</button>
      {onConfigure ? <button onClick={onConfigure}>Configure</button> : <p>No configure</p>}
      {configuring && <p>Loading modal</p>}
    </div>
  );
}

function ExampleModal({ plugin, open }: ConfigModalProps) {
  return open ? <p>Modal for {plugin.plugin_name}</p> : null;
}

describe("PluginSettingsList", () => {
  afterEach(() => {
    SETTINGS_ITEMS.clear();
    context.plugins = [];
    vi.clearAllMocks();
  });

  it("renders the row each plugin set, for the plugins the API returned", () => {
    SETTINGS_ITEMS.set("example", { listItem: ExampleRow });
    context.plugins = [state("example")];

    renderWithIntl(<PluginSettingsList />);

    expect(screen.getByText("Row for example")).toBeDefined();
  });

  it("puts each plugin's row in one list item, whatever the row renders", () => {
    SETTINGS_ITEMS.set("alpha", { listItem: ExampleRow });
    SETTINGS_ITEMS.set("beta", { listItem: ExampleRow });
    context.plugins = [state("alpha"), state("beta")];

    renderWithIntl(<PluginSettingsList />);

    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Row for alpha");
    expect(items[1]).toHaveTextContent("Row for beta");
  });

  it("lists the rows in plugin-name order", () => {
    SETTINGS_ITEMS.set("zeta", { listItem: ExampleRow });
    SETTINGS_ITEMS.set("alpha", { listItem: ExampleRow });
    context.plugins = [state("zeta"), state("alpha")];

    renderWithIntl(<PluginSettingsList />);

    const rows = screen.getAllByText((text) => text.startsWith("Row for "));
    expect(rows.map((row) => row.textContent)).toEqual(["Row for alpha", "Row for zeta"]);
  });

  it("leaves out a row whose plugin the API did not return", () => {
    SETTINGS_ITEMS.set("missing", { listItem: ExampleRow });

    renderWithIntl(<PluginSettingsList />);

    expect(screen.queryByText("Row for missing")).toBeNull();
    expect(screen.getByText("No plugins found")).toBeDefined();
  });

  it("turns on the plugin whose row asks for it", () => {
    SETTINGS_ITEMS.set("example", { listItem: ExampleRow });
    context.plugins = [state("example")];

    renderWithIntl(<PluginSettingsList />);
    fireEvent.click(screen.getByRole("button", { name: "Enable" }));

    expect(context.enablePlugin).toHaveBeenCalledWith("example");
  });

  it("gives a row no configure action when its plugin supplied no config modal", () => {
    SETTINGS_ITEMS.set("example", { listItem: ExampleRow });
    context.plugins = [state("example")];

    renderWithIntl(<PluginSettingsList />);

    expect(screen.getByText("No configure")).toBeDefined();
  });

  it("gives a row no configure action when its plugin's backend config declares no fields", () => {
    SETTINGS_ITEMS.set("example", {
      listItem: ExampleRow,
      loadConfigModal: async () => ({ default: ExampleModal }),
    });
    context.plugins = [state("example")];

    renderWithIntl(<PluginSettingsList />);

    expect(screen.getByText("No configure")).toBeDefined();
  });

  it("opens the config modal a plugin supplied from its row", async () => {
    SETTINGS_ITEMS.set("example", {
      listItem: ExampleRow,
      loadConfigModal: async () => ({ default: ExampleModal }),
    });
    context.plugins = [configurable("example")];

    renderWithIntl(<PluginSettingsList />);
    fireEvent.click(screen.getByRole("button", { name: "Configure" }));

    expect(await screen.findByText("Modal for example")).toBeDefined();
  });

  it("shows the loading config modal in its row, not between the rows", async () => {
    let load!: (module: { default: ComponentType<ConfigModalProps> }) => void;
    SETTINGS_ITEMS.set("example", {
      listItem: ExampleRow,
      loadConfigModal: () => new Promise((resolve) => (load = resolve)),
    });
    context.plugins = [configurable("example")];

    renderWithIntl(<PluginSettingsList />);
    fireEvent.click(screen.getByRole("button", { name: "Configure" }));

    expect(await screen.findByText("Loading modal")).toBeDefined();
    expect(screen.getByRole("list").children).toHaveLength(1);

    load({ default: ExampleModal });

    expect(await screen.findByText("Modal for example")).toBeDefined();
    expect(screen.queryByText("Loading modal")).toBeNull();
  });

  it("keeps the page and shows an error when a plugin's config modal fails to load", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    SETTINGS_ITEMS.set("example", {
      listItem: ExampleRow,
      loadConfigModal: () => Promise.reject(new Error("chunk failed")),
    });
    context.plugins = [configurable("example")];

    renderWithIntl(<PluginSettingsList />);
    fireEvent.click(screen.getByRole("button", { name: "Configure" }));

    expect(await screen.findByText("chunk failed")).toBeDefined();
    expect(screen.getByText("Row for example")).toBeDefined();
    consoleError.mockRestore();
  });
});

// A plugin with a display name and, optionally, its two switches set.
function named(
  pluginName: string,
  displayName: string,
  flags: Partial<Pick<PluginState, "enabled" | "system_enabled">> = {},
): PluginState {
  return {
    ...state(pluginName),
    ...flags,
    display: { display_name: displayName, description: "", icon: "plug" },
  };
}

function listTree() {
  return (
    <IntlTestProvider>
      <PluginSettingsList />
    </IntlTestProvider>
  );
}

// Shows the real settings rows for `plugins`; `refresh` re-renders after `context.plugins` changes.
function showPlugins(...plugins: PluginState[]) {
  for (const plugin of plugins) {
    SETTINGS_ITEMS.set(plugin.plugin_name, { listItem: SettingsListItem });
  }
  context.plugins = plugins;
  const user = userEvent.setup();
  const view = render(listTree());
  return {
    user,
    bar: screen.getByRole("combobox", { name: "Filter plugins" }),
    refresh: (next: PluginState[]) => {
      context.plugins = next;
      view.rerender(listTree());
    },
  };
}

function headings(): string[] {
  return screen.queryAllByRole("heading", { level: 3 }).map((heading) => heading.textContent ?? "");
}

const STATUS_PLUGINS = [
  named("a-on", "On"),
  named("b-off", "Off", { enabled: false }),
  named("c-blocked", "Blocked", { enabled: false, system_enabled: false }),
  named("d-blocked-on", "Blocked on", { system_enabled: false }),
];

describe("PluginSettingsList filter", () => {
  afterEach(() => {
    SETTINGS_ITEMS.clear();
    context.plugins = [];
  });

  it("narrows the rows to plugins whose name has the typed words", async () => {
    const { user, bar } = showPlugins(named("canvas", "Canvas LMS"), named("moodle", "Moodle"));
    await user.type(bar, "canv");

    expect(headings()).toEqual(["Canvas LMS"]);
  });

  it.each([
    ["is:enabled", ["On"]],
    ["is:disabled", ["Off"]],
    ["is:blocked", ["Blocked", "Blocked on"]],
    ["is:enabled,disabled", ["On", "Off"]],
    ["is:foo", []],
  ])("filters %s by status", async (query, expected) => {
    const { user, bar } = showPlugins(...STATUS_PLUGINS);
    await user.type(bar, query);

    expect(headings()).toEqual(expected);
  });

  it("offers the status values with their labels", async () => {
    const { user, bar } = showPlugins(...STATUS_PLUGINS);
    await user.type(bar, "is:");

    const blocked = screen.getAllByRole("option")[2];
    expect(within(blocked).getByText("is:blocked")).toBeDefined();
    expect(within(blocked).getByText("Switched off by an administrator")).toBeDefined();
  });

  it("says how many plugins match", async () => {
    const { user, bar } = showPlugins(...STATUS_PLUGINS);
    await user.type(bar, "is:enabled");

    expect(screen.getByRole("status")).toHaveTextContent("1 plugin matches");
  });

  it("shows the match count in the filter bar", async () => {
    const { user, bar } = showPlugins(named("canvas", "Canvas LMS"), named("moodle", "Moodle"));
    await user.type(bar, "canvas");

    expect(screen.getByText("1")).toBeInTheDocument();
  });

  it("says no plugins match and shows them all again on request", async () => {
    const { user, bar } = showPlugins(named("canvas", "Canvas LMS"), named("moodle", "Moodle"));
    await user.type(bar, "zzz");

    expect(screen.getByText("No plugins match this filter")).toBeDefined();
    await user.click(screen.getByRole("button", { name: "Show all plugins" }));

    expect(bar).toHaveValue("");
    expect(headings()).toEqual(["Canvas LMS", "Moodle"]);
    expect(bar).toHaveFocus();
  });

  it("shows no filter bar when there are no plugins", () => {
    renderWithIntl(<PluginSettingsList />);

    expect(screen.queryByRole("combobox")).toBeNull();
  });
});

// `count` plugins from "p01", named "Plugin 01" onwards; the `blocked` numbers are off system-wide.
function numbered(count: number, blocked: number[] = []): PluginState[] {
  return Array.from({ length: count }, (_, index) => {
    const number = String(index + 1).padStart(2, "0");
    const flags = blocked.includes(index + 1) ? { system_enabled: false } : {};
    return named(`p${number}`, `Plugin ${number}`, flags);
  });
}

const ABC = [named("a", "A"), named("b", "B"), named("c", "C")];

function disabled(plugins: PluginState[], pluginName: string): PluginState[] {
  return plugins.map((plugin) =>
    plugin.plugin_name === pluginName ? { ...plugin, enabled: false } : plugin,
  );
}

// A row that renders a list of its own, as a plugin's custom row may.
function RowWithItsOwnList({ plugin }: SettingsListItemProps) {
  return (
    <ul aria-label={`Notes for ${plugin.plugin_name}`}>
      <li>First note</li>
      <li>Second note</li>
    </ul>
  );
}

describe("PluginSettingsList paging and focus", () => {
  afterEach(() => {
    SETTINGS_ITEMS.clear();
    context.plugins = [];
  });

  it("shows ten rows and ten more on request", async () => {
    const { user } = showPlugins(...numbered(12));
    expect(screen.getAllByRole("listitem")).toHaveLength(10);

    await user.click(screen.getByRole("button", { name: "Load more" }));

    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(12);
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
    expect(rows[10]).toHaveFocus();
  });

  it("focuses the first new row even when it cannot be toggled", async () => {
    const { user } = showPlugins(...numbered(12, [11]));
    await user.click(screen.getByRole("button", { name: "Load more" }));

    expect(screen.getAllByRole("listitem")[10]).toHaveFocus();
  });

  it("names a focused row by its plugin, so a screen reader says where focus went", async () => {
    const { user } = showPlugins(...numbered(12));
    await user.click(screen.getByRole("button", { name: "Load more" }));

    expect(screen.getAllByRole("listitem")[10]).toHaveAccessibleName("Plugin 11");
  });

  it("focuses the first new row when rows render list items of their own", async () => {
    const plugins = numbered(12);
    for (const plugin of plugins) {
      SETTINGS_ITEMS.set(plugin.plugin_name, { listItem: RowWithItsOwnList });
    }
    context.plugins = plugins;
    const user = userEvent.setup();
    render(listTree());

    await user.click(screen.getByRole("button", { name: "Load more" }));

    expect(screen.getByRole("listitem", { name: "Plugin 11" })).toHaveFocus();
  });

  it("shows no Load more when ten or fewer rows match", () => {
    showPlugins(...numbered(10));

    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
  });

  it("goes back to ten rows when the query changes", async () => {
    const { user, bar } = showPlugins(...numbered(12));
    await user.click(screen.getByRole("button", { name: "Load more" }));
    await user.type(bar, "p");

    expect(screen.getAllByRole("listitem")).toHaveLength(10);
  });

  it("moves focus to the next row when the focused row stops matching", async () => {
    const { user, bar, refresh } = showPlugins(...ABC);
    await user.type(bar, "is:enabled");
    screen.getByRole("switch", { name: "Turn B on or off" }).focus();

    refresh(disabled(ABC, "b"));

    expect(headings()).toEqual(["A", "C"]);
    expect(screen.getAllByRole("listitem")[1]).toHaveFocus();
  });

  it("moves focus to the previous row when the last row stops matching", async () => {
    const { user, bar, refresh } = showPlugins(...ABC);
    await user.type(bar, "is:enabled");
    screen.getByRole("switch", { name: "Turn C on or off" }).focus();

    refresh(disabled(ABC, "c"));

    expect(headings()).toEqual(["A", "B"]);
    expect(screen.getAllByRole("listitem")[1]).toHaveFocus();
  });

  it("moves focus to the query bar when no row is left", async () => {
    const only = [named("a", "A")];
    const { user, bar, refresh } = showPlugins(...only);
    await user.type(bar, "is:enabled");
    screen.getByRole("switch", { name: "Turn A on or off" }).focus();

    refresh(disabled(only, "a"));

    expect(bar).toHaveFocus();
  });
});
