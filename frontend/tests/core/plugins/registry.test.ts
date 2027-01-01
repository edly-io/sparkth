import { afterEach, describe, it, expect } from "vitest";

import { getPlugin, registerPlugin, unregisterPlugin } from "@/core/plugins/registry";

afterEach(() => {
  unregisterPlugin("pageless-plugin");
});

describe("registerPlugin", () => {
  it("registers a plugin that has no page", () => {
    registerPlugin({ name: "pageless-plugin" });

    expect(getPlugin("pageless-plugin")?.name).toBe("pageless-plugin");
  });

  it("still refuses a definition without a name", () => {
    expect(() => registerPlugin({ name: "" })).toThrow();
  });
});
