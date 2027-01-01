import { afterEach, describe, it, expect } from "vitest";

import { generateStaticParams } from "@/app/dashboard/[pluginName]/page";
import { registerPlugin, unregisterPlugin } from "@/core/plugins/registry";

afterEach(() => {
  unregisterPlugin("exampleplugin");
  unregisterPlugin("pageless-plugin");
});

describe("generateStaticParams", () => {
  it("builds a page for every plugin core registered", () => {
    registerPlugin({
      name: "exampleplugin",
      loadComponent: () => Promise.resolve({ default: () => null }),
    });

    expect(generateStaticParams()).toContainEqual({ pluginName: "exampleplugin" });
  });

  it("builds no page for a plugin without one", () => {
    registerPlugin({ name: "pageless-plugin" });

    expect(generateStaticParams()).not.toContainEqual({ pluginName: "pageless-plugin" });
  });
});
