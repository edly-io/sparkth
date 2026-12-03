import { afterEach, describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const ctx = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));
vi.mock("@/core/plugins/context", () => ({ usePluginContext: () => ctx.value }));

import PluginsSettings from "@/app/dashboard/settings/page";
import type { PluginState } from "@/core/plugins/types";
import { SETTINGS_ITEMS, type SettingsListItemProps } from "@/lib/settings/slots";
import { IntlTestProvider } from "@/lib/testing/intl";
import { renderWithIntl } from "@/tests/intl";

const base = {
  plugins: [],
  loading: false,
  error: null,
  refreshPlugins: vi.fn(),
  enablePlugin: vi.fn(),
  disablePlugin: vi.fn(),
  updatePluginConfig: vi.fn(),
};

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

function ExampleRow({ plugin }: SettingsListItemProps) {
  return <p>Row for {plugin.plugin_name}</p>;
}

beforeEach(() => {
  ctx.value = { ...base };
  SETTINGS_ITEMS.set("example", { listItem: ExampleRow });
});

afterEach(() => {
  SETTINGS_ITEMS.clear();
});

describe("Settings page", () => {
  it("shows the page heading", () => {
    renderWithIntl(<PluginsSettings />);
    expect(screen.getByRole("heading", { name: "Settings" })).toBeDefined();
  });

  it("shows a load failure in an alert under the heading", () => {
    ctx.value = { ...base, error: "boom" };
    renderWithIntl(<PluginsSettings />);
    expect(screen.getByRole("heading", { name: "Settings" })).toBeDefined();
    expect(screen.getByRole("alert").textContent).toContain("Failed to load plugins: boom");
  });

  it("says when there are no plugins", () => {
    renderWithIntl(<PluginsSettings />);
    expect(screen.getByText("No plugins found")).toBeDefined();
  });

  it("shows the spinner during the first load", () => {
    ctx.value = { ...base, loading: true };
    renderWithIntl(<PluginsSettings />);
    expect(screen.getByText("Loading plugins...")).toBeDefined();
  });

  it("keeps the plugin list on screen while plugins refresh", () => {
    ctx.value = { ...base, loading: true, plugins: [state("example")] };
    renderWithIntl(<PluginsSettings />);
    expect(screen.queryByText("Loading plugins...")).toBeNull();
    expect(screen.getByText("Row for example")).toBeDefined();
  });

  it("keeps a typed query while plugins refresh", async () => {
    const tree = () => (
      <IntlTestProvider>
        <PluginsSettings />
      </IntlTestProvider>
    );
    ctx.value = { ...base, plugins: [state("example")] };
    const user = userEvent.setup();
    const view = render(tree());
    await user.type(screen.getByRole("combobox", { name: "Filter plugins" }), "ex");

    ctx.value = { ...ctx.value, loading: true };
    view.rerender(tree());

    expect(screen.getByRole("combobox", { name: "Filter plugins" })).toHaveValue("ex");
  });
});
