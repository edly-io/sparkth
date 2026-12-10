import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";

import { listUsers } from "@/core/users/client";
import { useUserSearch } from "@/core/users/hooks";

vi.mock("@/core/users/client", () => ({ listUsers: vi.fn() }));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("useUserSearch", () => {
  const SARA = { id: 17, name: "Sara Ahmed", username: "sara", email: "sara@example.com" };

  it("searches only once two letters are typed, and lists what the server found", async () => {
    vi.mocked(listUsers).mockResolvedValue([SARA]);
    const { result } = renderHook(() => useUserSearch("test-token"));

    act(() => result.current.setSearch("s"));
    expect(result.current.matching).toEqual([]);
    act(() => result.current.setSearch("sa"));

    await waitFor(() => expect(result.current.matching).toEqual([SARA]));
    expect(result.current.isAnswered).toBe(true);
    expect(listUsers).toHaveBeenCalledWith("test-token", { identifier: "sa", limit: 10 });
  });

  it("says when the search fails", async () => {
    vi.mocked(listUsers).mockRejectedValue(new Error("boom"));
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { result } = renderHook(() => useUserSearch("test-token"));

    act(() => result.current.setSearch("sa"));

    await waitFor(() => expect(result.current.hasFailed).toBe(true));
    expect(result.current.matching).toEqual([]);
    act(() => result.current.setSearch("sar"));

    expect(result.current.hasFailed).toBe(false);
  });

  it("says when it is waiting for an answer", async () => {
    vi.mocked(listUsers).mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useUserSearch("test-token"));

    act(() => result.current.setSearch("sa"));

    await waitFor(() => expect(result.current.isLoading).toBe(true));
  });
});
