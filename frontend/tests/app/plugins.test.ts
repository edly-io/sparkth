/// <reference types="vite/client" />
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { describe, it, expect, vi } from "vitest";

describe("plugin registration", () => {
  it("registers every plugin in the PLUGINS slot", async () => {
    vi.resetModules();
    const { PLUGINS: freshPlugins } = await import("@/lib/plugins/slots");
    freshPlugins.set("exampleplugin", {
      name: "exampleplugin",
      loadComponent: () => Promise.resolve({ default: () => null }),
    });

    await import("@/app/plugins");
    const { getPlugin } = await import("@/core/plugins/registry");

    expect(getPlugin("exampleplugin")?.name).toBe("exampleplugin");
  });

  it("loads the plugins without naming any", () => {
    const frontend = path.resolve(__dirname, "../..");
    const folders = readdirSync(path.join(frontend, "plugins"), { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .map((entry) => entry.name);
    const loaders = ["app/plugins.ts", "app/pluginModules.ts"].map((file) =>
      readFileSync(path.join(frontend, file), "utf8"),
    );

    const named = folders.filter((folder) =>
      loaders.some((source) => source.includes(`@/plugins/${folder}`)),
    );
    expect(named).toEqual([]);
  });

  it("has a source of objects for every scope a plugin registers", async () => {
    await import("@/app/plugins");
    const { SCOPE_OBJECT_SOURCES } = await import("@/lib/permissions/slots");
    const { slotItems } = await import("@/lib/slots");
    const generated = import.meta.glob<{ PERMISSION_SCOPES?: readonly string[] }>(
      "@/plugins/*/src/permissions.ts",
      { eager: true },
    );

    const registered = Object.values(generated).flatMap((file) => file.PERMISSION_SCOPES ?? []);
    const sourced: string[] = slotItems(SCOPE_OBJECT_SOURCES).map(([, source]) => source.scope);
    expect(registered.filter((scope) => !sourced.includes(scope))).toEqual([]);
  });
});
