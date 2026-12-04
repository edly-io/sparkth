import React, { type ReactNode } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, waitFor, act } from "@testing-library/react";

import { PluginProvider, usePluginContext } from "@/core/plugins/context";
import type { PluginState } from "@/core/plugins/types";

vi.mock("@/core/auth/tokens", () => ({
  getStoredToken: vi.fn().mockReturnValue(null),
}));

function mockFetch(body: unknown, status = 200) {
  return vi
    .spyOn(globalThis, "fetch")
    .mockImplementation(async () => new Response(JSON.stringify(body), { status }));
}

function sentRequests(spy: ReturnType<typeof mockFetch>): Request[] {
  return spy.mock.calls.map((call) => call[0] as Request);
}

function wrapper({ children }: { children: ReactNode }) {
  return React.createElement(PluginProvider, { token: "test-token", children });
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("PluginProvider api calls", () => {
  it("GETs /api/v1/plugins/ with the bearer token on mount", async () => {
    const spy = mockFetch([]);

    const { result } = renderHook(() => usePluginContext(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));

    const request = sentRequests(spy)[0];
    expect(new URL(request.url).pathname).toBe("/api/v1/plugins/");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
  });

  it("enablePlugin PATCHes the enable endpoint", async () => {
    const spy = mockFetch([]);

    const { result } = renderHook(() => usePluginContext(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    await act(() => result.current.enablePlugin("compose"));

    const request = sentRequests(spy).find((r) =>
      new URL(r.url).pathname.endsWith("/compose/enable"),
    );
    expect(request).toBeDefined();
    expect(new URL(request!.url).pathname).toBe("/api/v1/plugins/compose/enable");
    expect(request!.method).toBe("PATCH");
    expect(request!.headers.get("authorization")).toBe("Bearer test-token");
  });

  it("disablePlugin PATCHes the disable endpoint", async () => {
    const spy = mockFetch([]);

    const { result } = renderHook(() => usePluginContext(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    await act(() => result.current.disablePlugin("compose"));

    const request = sentRequests(spy).find((r) =>
      new URL(r.url).pathname.endsWith("/compose/disable"),
    );
    expect(request).toBeDefined();
    expect(request!.method).toBe("PATCH");
  });

  it("updatePluginConfig PUTs the merged config", async () => {
    const spy = mockFetch([]);

    const { result } = renderHook(() => usePluginContext(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    await act(() => result.current.updatePluginConfig("compose", { key: "v" }));

    const request = sentRequests(spy).find((r) =>
      new URL(r.url).pathname.endsWith("/compose/config"),
    );
    expect(request).toBeDefined();
    expect(new URL(request!.url).pathname).toBe("/api/v1/plugins/compose/config");
    expect(request!.method).toBe("PUT");
    await expect(request!.clone().json()).resolves.toEqual({ config: { key: "v" } });
  });

  it("surfaces the backend detail when the mount fetch fails", async () => {
    mockFetch({ detail: "Forbidden" }, 403);

    const { result } = renderHook(() => usePluginContext(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));

    expect(result.current.error).toBe("Failed to fetch plugins: Forbidden");
  });
});

describe("plugin context callApi", () => {
  // callApi uses raw fetch(url, init), so the headers are in the second argument.
  function sentHeaders(spy: ReturnType<typeof mockFetch>): Headers {
    const init = spy.mock.calls.at(-1)?.[1] as RequestInit;
    return new Headers(init.headers);
  }

  it("sends the bearer token", async () => {
    const spy = mockFetch([]);
    const { result } = renderHook(() => usePluginContext(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));

    await result.current.createPluginContext("slack").callApi("logs");

    expect(sentHeaders(spy).get("authorization")).toBe("Bearer test-token");
  });

  it("sends no authorization header without a token", async () => {
    const spy = mockFetch({});
    const { result } = renderHook(() => usePluginContext(), {
      wrapper: ({ children }: { children: ReactNode }) =>
        React.createElement(PluginProvider, { token: null, children }),
    });
    await waitFor(() => expect(result.current.loading).toBe(false));

    await result.current.createPluginContext("slack").callApi("logs");

    expect(sentHeaders(spy).has("authorization")).toBe(false);
  });
});

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

/** Answers the mount fetch with no plugins and holds every later fetch until the test answers it. */
function holdRefreshes(): Array<(response: Response) => void> {
  const answers: Array<(response: Response) => void> = [];
  vi.spyOn(globalThis, "fetch")
    .mockImplementationOnce(async () => jsonResponse([]))
    .mockImplementation(() => new Promise<Response>((resolve) => answers.push(resolve)));
  return answers;
}

/** Lets every pending promise settle. */
function flush(): Promise<void> {
  return act(() => new Promise<void>((resolve) => setTimeout(resolve, 0)));
}

function pluginState(enabled: boolean): PluginState {
  return {
    plugin_name: "a",
    enabled,
    system_enabled: true,
    config: {},
    config_schema: {},
    is_core: true,
    display: null,
    sidebar: null,
    has_frontend: false,
    secrets_set: [],
    masked_secrets: {},
  };
}

const older = [pluginState(false)];
const newer = [pluginState(true)];

async function startTwoRefreshes() {
  const answers = holdRefreshes();
  const { result } = renderHook(() => usePluginContext(), { wrapper });
  await waitFor(() => expect(result.current.loading).toBe(false));
  act(() => {
    void result.current.refreshPlugins();
    void result.current.refreshPlugins();
  });
  await waitFor(() => expect(answers).toHaveLength(2));
  return { result, answers };
}

describe("refreshPlugins order", () => {
  it("keeps the newest refresh when an older one answers last", async () => {
    const { result, answers } = await startTwoRefreshes();

    answers[1](jsonResponse(newer));
    await flush();
    answers[0](jsonResponse(older));
    await flush();

    expect(result.current.loading).toBe(false);
    expect(result.current.plugins).toEqual(newer);
  });

  it("shows an older refresh that answers first until the newer one arrives", async () => {
    const { result, answers } = await startTwoRefreshes();

    answers[0](jsonResponse(older));
    await flush();
    expect(result.current.plugins).toEqual(older);

    answers[1](jsonResponse(newer));
    await waitFor(() => expect(result.current.plugins).toEqual(newer));
  });

  it("ignores an older refresh that fails after a newer one succeeded", async () => {
    const { result, answers } = await startTwoRefreshes();

    answers[1](jsonResponse(newer));
    await flush();
    answers[0](jsonResponse({ detail: "boom" }, 500));
    await flush();

    expect(result.current.error).toBeNull();
    expect(result.current.plugins).toEqual(newer);
  });

  it("keeps the newest failure when an older refresh succeeds after it", async () => {
    const { result, answers } = await startTwoRefreshes();

    answers[1](jsonResponse({ detail: "boom" }, 500));
    await flush();
    answers[0](jsonResponse(older));
    await flush();

    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBe("Failed to fetch plugins: boom");
    expect(result.current.plugins).toEqual([]);
  });

  it("drops a refresh that answers after sign-out", async () => {
    const answers = holdRefreshes();
    let token: string | null = "test-token";
    const { result, rerender } = renderHook(() => usePluginContext(), {
      wrapper: ({ children }: { children: ReactNode }) =>
        React.createElement(PluginProvider, { token, children }),
    });
    await waitFor(() => expect(result.current.loading).toBe(false));
    act(() => {
      void result.current.refreshPlugins();
    });
    await waitFor(() => expect(answers).toHaveLength(1));

    token = null;
    rerender();
    answers[0](jsonResponse(newer));
    await flush();

    expect(result.current.plugins).toEqual([]);
  });
});

describe("PluginProvider loading", () => {
  it("is not loading again while a refresh is pending", async () => {
    const answers = holdRefreshes();
    const { result } = renderHook(() => usePluginContext(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));

    act(() => {
      void result.current.refreshPlugins();
    });
    await waitFor(() => expect(answers).toHaveLength(1));

    expect(result.current.loading).toBe(false);
  });

  it("is loading again for a new token until its plugins arrive", async () => {
    const answers = holdRefreshes();
    let token = "first-token";
    const { result, rerender } = renderHook(() => usePluginContext(), {
      wrapper: ({ children }: { children: ReactNode }) =>
        React.createElement(PluginProvider, { token, children }),
    });
    await waitFor(() => expect(result.current.loading).toBe(false));

    token = "second-token";
    rerender();
    await waitFor(() => expect(answers).toHaveLength(1));
    expect(result.current.loading).toBe(true);

    answers[0](jsonResponse(newer));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.plugins).toEqual(newer);
  });
});
