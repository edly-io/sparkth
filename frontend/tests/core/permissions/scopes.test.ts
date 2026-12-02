import { describe, it, expect } from "vitest";
import { getStoredScope } from "@/core/permissions/scopes";

describe("getStoredScope", () => {
  it("is the scope kind alone when the scope names no object", () => {
    expect(getStoredScope("global", null)).toBe("global");
  });

  it("joins the scope kind and its object with a colon", () => {
    expect(getStoredScope("plugin", "openedx")).toBe("plugin:openedx");
  });
});
