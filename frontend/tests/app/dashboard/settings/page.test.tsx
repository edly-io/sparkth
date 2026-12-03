import { afterEach, describe, it, expect, vi, beforeEach } from "vitest";
import { screen } from "@testing-library/react";

const ctx = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));
vi.mock("@/core/plugins/context", () => ({ usePluginContext: () => ctx.value }));

import PluginsSettings from "@/app/dashboard/settings/page";
import type { PluginState } from "@/core/plugins/types";
import { SETTINGS_ITEMS, type SettingsListItemProps } from "@/lib/settings/slots";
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
});
