import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { ApiRequestError } from "@/lib/api";
import { useLoadById } from "@/lib/api/hooks";

type Course = { id: number; title: string };

const load = vi.fn<(token: string, id: number) => Promise<Course>>();

function renderLoader(token: string | null, id: number | null) {
  return renderHook(({ token, id }) => useLoadById(token, id, load), {
    initialProps: { token, id },
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("useLoadById", () => {
  it("loads the item with the token and id, and is loading until it arrives", async () => {
    load.mockResolvedValue({ id: 4, title: "Algebra" });
    const { result } = renderLoader("test-token", 4);

    expect(result.current.state).toEqual({ status: "loading" });
    await waitFor(() =>
      expect(result.current.state).toEqual({
        status: "loaded",
        value: { id: 4, title: "Algebra" },
      }),
    );
    expect(load).toHaveBeenCalledWith("test-token", 4);
  });

  it("is missing, without loading, when there is no id", () => {
    const { result } = renderLoader("test-token", null);

    expect(result.current.state).toEqual({ status: "missing" });
    expect(load).not.toHaveBeenCalled();
  });

  it("keeps loading, without asking, until there is a token", () => {
    const { result } = renderLoader(null, 4);

    expect(result.current.state).toEqual({ status: "loading" });
    expect(load).not.toHaveBeenCalled();
  });

  it.each([
    ["does not exist", 404],
    ["is refused to the signed-in user", 403],
  ])("is missing, and logs nothing, when the item %s", async (_, status) => {
    load.mockRejectedValue(new ApiRequestError({ message: "no", fieldErrors: {} }, status));
    const { result } = renderLoader("test-token", 4);

    await waitFor(() => expect(result.current.state).toEqual({ status: "missing" }));
    expect(console.error).not.toHaveBeenCalled();
  });

  it("fails, and logs the error, when loading fails any other way", async () => {
    load.mockRejectedValue(new Error("boom"));
    const { result } = renderLoader("test-token", 4);

    await waitFor(() => expect(result.current.state).toEqual({ status: "failed" }));
    expect(console.error).toHaveBeenCalled();
  });

  it("loads again when the id changes, ignoring an answer for the last id", async () => {
    let finishFirst: (course: Course) => void = () => {};
    load.mockImplementationOnce(() => new Promise((resolve) => (finishFirst = resolve)));
    load.mockResolvedValueOnce({ id: 5, title: "Biology" });
    const { result, rerender } = renderLoader("test-token", 4);

    rerender({ token: "test-token", id: 5 });
    await waitFor(() => expect(result.current.state.status).toBe("loaded"));
    act(() => finishFirst({ id: 4, title: "Algebra" }));

    expect(result.current.state).toEqual({
      status: "loaded",
      value: { id: 5, title: "Biology" },
    });
  });

  it("changes the loaded item with update, and nothing while there is none", async () => {
    load.mockResolvedValue({ id: 4, title: "Algebra" });
    const { result } = renderLoader("test-token", 4);

    act(() => result.current.update((course) => ({ ...course, title: "Too early" })));
    expect(result.current.state).toEqual({ status: "loading" });

    await waitFor(() => expect(result.current.state.status).toBe("loaded"));
    act(() => result.current.update((course) => ({ ...course, title: "Geometry" })));

    expect(result.current.state).toEqual({
      status: "loaded",
      value: { id: 4, title: "Geometry" },
    });
  });
});
