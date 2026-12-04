import { describe, it, expect } from "vitest";
import { getStoredScope, isScopeComplete } from "@/core/permissions/scopes";

describe("getStoredScope", () => {
  it("is the scope kind alone when the scope names no object", () => {
    expect(getStoredScope("global", null)).toBe("global");
  });

  it("joins the scope kind and its object with a colon", () => {
    expect(getStoredScope("plugin", "openedx")).toBe("plugin:openedx");
  });
});

describe("isScopeComplete", () => {
  it("is complete for a scope that names no object", () => {
    expect(isScopeComplete({ scope: "global", object: null })).toBe(true);
    expect(isScopeComplete({ scope: "whitelist", object: null })).toBe(true);
  });

  it("needs the object for a scope that names one", () => {
    expect(isScopeComplete({ scope: "group", object: null })).toBe(false);
    expect(isScopeComplete({ scope: "group", object: { id: "3", name: "CS staff" } })).toBe(true);
  });

  it("is not complete before a scope is chosen", () => {
    expect(isScopeComplete(null)).toBe(false);
  });
});
