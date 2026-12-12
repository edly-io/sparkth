import { describe, it, expect } from "vitest";
import { getStoredScope, isCoreScope, isObjectlessScope } from "@/core/permissions/scopes";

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

describe("isCoreScope", () => {
  it.each(["global", "group", "plugin", "role", "user", "whitelist"])(
    "is true for %s, which core registers",
    (scope) => {
      expect(isCoreScope(scope)).toBe(true);
    },
  );

  it.each(["conversation", "course"])("is false for %s, which core does not register", (scope) => {
    expect(isCoreScope(scope)).toBe(false);
  });
});
