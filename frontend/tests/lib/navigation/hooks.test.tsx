import { describe, expect, it, vi } from "vitest";
import { renderHook } from "@testing-library/react";
import { useIdParam } from "@/lib/navigation/hooks";

const nav = vi.hoisted(() => ({ query: "" }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(nav.query) }));

describe("useIdParam", () => {
  it("gives the whole-number id the query string names", () => {
    nav.query = "role=7";

    expect(renderHook(() => useIdParam("role")).result.current).toBe(7);
  });

  it.each(["", "role=abc", "role=0", "role=-3", "role=1.5", "id=7"])(
    "gives nothing for %j",
    (query) => {
      nav.query = query;

      expect(renderHook(() => useIdParam("role")).result.current).toBeNull();
    },
  );
});
