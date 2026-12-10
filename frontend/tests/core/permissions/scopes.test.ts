import { describe, it, expect } from "vitest";
import { getStoredScope, isScopeSelected } from "@/core/permissions/scopes";

describe("getStoredScope", () => {
  it("is the scope kind alone when the scope names no object", () => {
    expect(getStoredScope("global", null)).toBe("global");
  });

  it("joins the scope kind and its object with a colon", () => {
    expect(getStoredScope("plugin", "openedx")).toBe("plugin:openedx");
  });
});

describe("isScopeSelected", () => {
  it("is complete for a scope that names no object", () => {
    expect(isScopeSelected({ name: "global", object: null })).toBe(true);
    expect(isScopeSelected({ name: "whitelist", object: null })).toBe(true);
  });

  it("needs the object for a scope that names one", () => {
    expect(isScopeSelected({ name: "group", object: null })).toBe(false);
    expect(isScopeSelected({ name: "group", object: { id: "3", name: "CS staff" } })).toBe(true);
  });

  it("is not complete before a scope is chosen", () => {
    expect(isScopeSelected(null)).toBe(false);
  });
});
