import { describe, it, expect } from "vitest";
import { getStoredScope, isObjectlessScope } from "@/core/permissions/scopes";

describe("getStoredScope", () => {
  it("is the scope kind alone when the scope names no object", () => {
    expect(getStoredScope("global", null)).toBe("global");
  });

  it("joins the scope kind and its object with a colon", () => {
    expect(getStoredScope("plugin", "openedx")).toBe("plugin:openedx");
  });
});

describe("isObjectlessScope", () => {
  it.each(["global", "whitelist"])("is true for %s, which names no object", (scope) => {
    expect(isObjectlessScope(scope)).toBe(true);
  });

  it.each(["group", "plugin", "conversation", "course"])(
    "is false for %s, which names an object or is not a core scope",
    (scope) => {
      expect(isObjectlessScope(scope)).toBe(false);
    },
  );
});
