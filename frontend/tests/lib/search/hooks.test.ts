import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";

import { useDebouncedValue } from "@/lib/search/hooks";

describe("useDebouncedValue", () => {
  const renderDebounced = (value: string) =>
    renderHook(({ typed }) => useDebouncedValue(typed, 300), { initialProps: { typed: value } });

  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("gives the first value at once", () => {
    const { result } = renderDebounced("a");

    expect(result.current).toBe("a");
  });

  it("keeps the earlier value until the new one has stayed for the delay", () => {
    const { result, rerender } = renderDebounced("a");

    rerender({ typed: "ab" });
    act(() => vi.advanceTimersByTime(299));
    expect(result.current).toBe("a");

    act(() => vi.advanceTimersByTime(1));
    expect(result.current).toBe("ab");
  });

  it("starts the wait again on each change", () => {
    const { result, rerender } = renderDebounced("a");

    rerender({ typed: "ab" });
    act(() => vi.advanceTimersByTime(200));
    rerender({ typed: "abc" });
    act(() => vi.advanceTimersByTime(200));
    expect(result.current).toBe("a");

    act(() => vi.advanceTimersByTime(100));
    expect(result.current).toBe("abc");
  });
});
