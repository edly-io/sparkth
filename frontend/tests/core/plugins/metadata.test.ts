import { describe, it, expect } from "vitest";

import { displayNameOf, getPluginStatus, isPluginUsable } from "@/core/plugins/metadata";
import type { PluginState } from "@/core/plugins/types";

function state(overrides: Partial<PluginState> & { plugin_name: string }): PluginState {
  return {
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
    ...overrides,
  };
}

describe("displayNameOf", () => {
  it("uses the backend-declared display name", () => {
    const plugin = state({
      plugin_name: "compose",
      display: {
        display_name: "Create Course",
        description: "Build courses with AI",
        icon: "plus",
      },
    });
    expect(displayNameOf(plugin)).toBe("Create Course");
  });

  it("falls back to the plugin name when no display info is declared", () => {
    expect(displayNameOf(state({ plugin_name: "canvas" }))).toBe("canvas");
  });
});

describe("isPluginUsable", () => {
  it.each([
    [true, true, true],
    [true, false, false],
    [false, true, false],
    [false, false, false],
  ])("enabled=%s system_enabled=%s is usable=%s", (enabled, system_enabled, usable) => {
    const plugin = state({ plugin_name: "canvas", enabled, system_enabled });
    expect(isPluginUsable(plugin)).toBe(usable);
  });
});

describe("getPluginStatus", () => {
  it.each([
    [true, true, "enabled"],
    [false, true, "disabled"],
    [true, false, "blocked"],
    [false, false, "blocked"],
  ] as const)("enabled=%s system_enabled=%s is %s", (enabled, system_enabled, status) => {
    const plugin = state({ plugin_name: "canvas", enabled, system_enabled });
    expect(getPluginStatus(plugin)).toBe(status);
  });
});
