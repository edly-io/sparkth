import { describe, expect, it } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { useOptionFilter } from "@/core/components/ui/hooks";

describe("useOptionFilter", () => {
  it("keeps every option until something is searched", () => {
    const { result } = renderHook(() => useOptionFilter(["Apple", "Banana"], (fruit) => fruit));

    expect(result.current.matching).toEqual(["Apple", "Banana"]);
  });

  it("keeps the options containing the search, ignoring case and spaces around it", () => {
    const { result } = renderHook(() =>
      useOptionFilter(["Apple", "Banana", "Cherry"], (fruit) => fruit),
    );

    act(() => result.current.setSearch("  AN "));

    expect(result.current.search).toBe("  AN ");
    expect(result.current.matching).toEqual(["Banana"]);
  });
});
