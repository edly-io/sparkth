import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";

import {
  checkPermissions,
  listPermissions,
  type PermissionCheckQuery,
} from "@/core/permissions/client";
import {
  usePagedList,
  usePermissionCheck,
  usePermissionChecks,
  usePermissionList,
  useRoleAccess,
} from "@/core/permissions/hooks";
import type { PermissionResponse } from "@/core/permissions/types";

vi.mock("@/core/permissions/client", () => ({
  checkPermissions: vi.fn(),
  listPermissions: vi.fn(),
}));

const mockChecks = vi.mocked(checkPermissions);
const mockListPermissions = vi.mocked(listPermissions);

const PERMISSION_CHECKS: PermissionCheckQuery[] = [
  { permission: "email.whitelist.read", scope: "whitelist" },
  { permission: "email.whitelist.create", scope: "whitelist" },
];

beforeEach(() => {
  vi.clearAllMocks();
});

describe("usePermissionCheck", () => {
  it("stays checking without a token", () => {
    const { result } = renderHook(() =>
      usePermissionCheck(null, "analytics.read", { scope: "global" }),
    );

    expect(result.current).toBe("checking");
    expect(mockChecks).not.toHaveBeenCalled();
  });

  it("asks its one check in a batch and is allowed when the backend grants it", async () => {
    mockChecks.mockResolvedValue([true]);

    const { result } = renderHook(() =>
      usePermissionCheck("tok", "email.whitelist.read", { scope: "whitelist" }),
    );

    await waitFor(() => expect(result.current).toBe("allowed"));
    expect(mockChecks).toHaveBeenCalledTimes(1);
    expect(mockChecks).toHaveBeenCalledWith("tok", [
      { permission: "email.whitelist.read", scope: "whitelist" },
    ]);
  });

  it("is denied when the backend refuses", async () => {
    mockChecks.mockResolvedValue([false]);

    const { result } = renderHook(() =>
      usePermissionCheck("tok", "analytics.read", { scope: "global" }),
    );

    await waitFor(() => expect(result.current).toBe("denied"));
  });

  it("fails closed when the check errors", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    mockChecks.mockRejectedValue(new Error("network"));

    const { result } = renderHook(() =>
      usePermissionCheck("tok", "analytics.read", { scope: "global" }),
    );

    await waitFor(() => expect(result.current).toBe("denied"));
  });
});

describe("usePermissionChecks", () => {
  it("stays checking without a token", () => {
    const { result } = renderHook(() => usePermissionChecks(null, PERMISSION_CHECKS));

    expect(result.current).toEqual(["checking", "checking"]);
    expect(mockChecks).not.toHaveBeenCalled();
  });

  it("maps each answer to allowed or denied, in order", async () => {
    mockChecks.mockResolvedValue([true, false]);

    const { result } = renderHook(() => usePermissionChecks("tok", PERMISSION_CHECKS));

    await waitFor(() => expect(result.current).toEqual(["allowed", "denied"]));
    expect(mockChecks).toHaveBeenCalledWith("tok", PERMISSION_CHECKS);
  });

  it("denies every check when the batch errors", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    mockChecks.mockRejectedValue(new Error("network"));

    const { result } = renderHook(() => usePermissionChecks("tok", PERMISSION_CHECKS));

    await waitFor(() => expect(result.current).toEqual(["denied", "denied"]));
  });

  it("goes back to checking when the token changes, ignoring the old answers", async () => {
    let resolveOld: (answers: boolean[]) => void = () => {};
    mockChecks.mockReturnValueOnce(new Promise((resolve) => (resolveOld = resolve)));
    mockChecks.mockReturnValueOnce(new Promise(() => {}));

    const { result, rerender } = renderHook(
      ({ token }) => usePermissionChecks(token, PERMISSION_CHECKS),
      {
        initialProps: { token: "old" },
      },
    );
    rerender({ token: "new" });
    await act(async () => resolveOld([true, true]));

    expect(mockChecks).toHaveBeenCalledTimes(2);
    expect(result.current).toEqual(["checking", "checking"]);
  });

  it("asks once when given an inline checks array", async () => {
    mockChecks.mockResolvedValue([true]);

    const { result } = renderHook(() =>
      usePermissionChecks("tok", [{ permission: "analytics.read", scope: "global" }]),
    );
    await waitFor(() => expect(result.current).toEqual(["allowed"]));

    expect(mockChecks).toHaveBeenCalledTimes(1);
  });

  it("asks once across rerenders when the checks array is stable", async () => {
    mockChecks.mockResolvedValue([true, true]);

    const { result, rerender } = renderHook(() => usePermissionChecks("tok", PERMISSION_CHECKS));
    await waitFor(() => expect(result.current).toEqual(["allowed", "allowed"]));
    rerender();

    expect(mockChecks).toHaveBeenCalledTimes(1);
  });
});

const PERMISSIONS: PermissionResponse[] = [
  {
    name: "role.read",
    label: "See roles",
    description: "See roles.",
    category: "Users & access",
    risks: [],
    requires: [],
  },
];

describe("usePermissionList", () => {
  it("stays idle and asks nothing until loaded", () => {
    const { result } = renderHook(() => usePermissionList("tok"));

    expect(result.current.permissionList).toEqual({ status: "idle" });
    expect(mockListPermissions).not.toHaveBeenCalled();
  });

  it("loads the permissions when asked", async () => {
    mockListPermissions.mockResolvedValue(PERMISSIONS);
    const { result } = renderHook(() => usePermissionList("tok"));

    act(() => result.current.load());

    expect(result.current.permissionList).toEqual({ status: "loading" });
    await waitFor(() =>
      expect(result.current.permissionList).toEqual({
        status: "loaded",
        permissions: PERMISSIONS,
      }),
    );
    expect(mockListPermissions).toHaveBeenCalledWith("tok");
  });

  it("loads once, however often it is asked", async () => {
    mockListPermissions.mockResolvedValue(PERMISSIONS);
    const { result } = renderHook(() => usePermissionList("tok"));

    act(() => result.current.load());
    act(() => result.current.load());
    await waitFor(() => expect(result.current.permissionList.status).toBe("loaded"));
    act(() => result.current.load());

    expect(mockListPermissions).toHaveBeenCalledTimes(1);
  });

  it("says so when loading fails", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    mockListPermissions.mockRejectedValue(new Error("network down"));
    const { result } = renderHook(() => usePermissionList("tok"));

    act(() => result.current.load());

    await waitFor(() => expect(result.current.permissionList).toEqual({ status: "failed" }));
  });

  it("asks again after a failure", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    mockListPermissions.mockRejectedValueOnce(new Error("network down"));
    mockListPermissions.mockResolvedValueOnce(PERMISSIONS);
    const { result } = renderHook(() => usePermissionList("tok"));

    act(() => result.current.load());
    await waitFor(() => expect(result.current.permissionList).toEqual({ status: "failed" }));
    act(() => result.current.load());

    await waitFor(() => expect(result.current.permissionList.status).toBe("loaded"));
    expect(mockListPermissions).toHaveBeenCalledTimes(2);
  });

  it("asks nothing without a token", () => {
    const { result } = renderHook(() => usePermissionList(null));

    act(() => result.current.load());

    expect(result.current.permissionList).toEqual({ status: "idle" });
    expect(mockListPermissions).not.toHaveBeenCalled();
  });
});

describe("useRoleAccess", () => {
  it("asks once about creating roles and changing, deleting or taking away the role named", async () => {
    mockChecks.mockResolvedValue([true, true, true, true, true]);

    const { result } = renderHook(() => useRoleAccess("tok", 7));

    await waitFor(() =>
      expect(result.current).toEqual({
        canCreate: true,
        canChange: true,
        canDelete: true,
        canRevoke: true,
      }),
    );
    expect(mockChecks).toHaveBeenCalledTimes(1);
    expect(mockChecks).toHaveBeenCalledWith("tok", [
      { permission: "role.create", scope: "global" },
      { permission: "role.update", scope: "global" },
      { permission: "role.delete", scope: "role", scopeObjectId: "7" },
      { permission: "role.update", scope: "role", scopeObjectId: "7" },
      { permission: "role.revoke", scope: "role", scopeObjectId: "7" },
    ]);
  });

  it("asks about creating and deleting roles in general when no role is named", async () => {
    mockChecks.mockResolvedValue([true, true, true]);

    const { result } = renderHook(() => useRoleAccess("tok"));

    await waitFor(() =>
      expect(result.current).toEqual({
        canCreate: true,
        canChange: false,
        canDelete: true,
        canRevoke: false,
      }),
    );
    expect(mockChecks).toHaveBeenCalledWith("tok", [
      { permission: "role.create", scope: "global" },
      { permission: "role.update", scope: "global" },
      { permission: "role.delete", scope: "role" },
    ]);
  });

  it.each([
    ["role.create", [false, true, true, true]],
    ["role.update", [true, false, true, true]],
  ])("can't create without %s everywhere", async (_, answers) => {
    mockChecks.mockResolvedValue(answers);

    const { result } = renderHook(() => useRoleAccess("tok", 7));

    await waitFor(() => expect(result.current.canChange).toBe(true));
    expect(result.current.canCreate).toBe(false);
  });

  it("allows nothing until the answer arrives", () => {
    mockChecks.mockReturnValue(new Promise(() => {}));

    const { result } = renderHook(() => useRoleAccess("tok", 7));

    expect(result.current).toEqual({
      canCreate: false,
      canChange: false,
      canDelete: false,
      canRevoke: false,
    });
  });
});

describe("usePagedList", () => {
  const PAGE_SIZE = 2;
  const renderPagedList = (load: (token: string) => Promise<string[]>, token: string | null) =>
    renderHook(({ loader }) => usePagedList(token, loader, PAGE_SIZE), {
      initialProps: { loader: load },
    });

  beforeEach(() => {
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("shows one page and knows there is another when an entry beyond it comes back", async () => {
    const load = vi.fn().mockResolvedValue(["a", "b", "c"]);
    const { result } = renderPagedList(load, "test-token");

    await waitFor(() => expect(result.current.list.status).toBe("loaded"));

    expect(result.current.list).toMatchObject({ entries: ["a", "b"], hasNextPage: true });
    expect(load).toHaveBeenCalledWith("test-token", { limit: PAGE_SIZE + 1, offset: 0 });
  });

  it("has no next page when exactly one page comes back", async () => {
    const load = vi.fn().mockResolvedValue(["a", "b"]);
    const { result } = renderPagedList(load, "test-token");

    await waitFor(() => expect(result.current.list.status).toBe("loaded"));

    expect(result.current.list).toMatchObject({ entries: ["a", "b"], hasNextPage: false });
  });

  it("adds the next page from where the list ends and reports the first entry added", async () => {
    const load = vi.fn().mockResolvedValueOnce(["a", "b", "c"]).mockResolvedValueOnce(["c"]);
    const { result } = renderPagedList(load, "test-token");
    await waitFor(() => expect(result.current.list.status).toBe("loaded"));

    let firstAdded: string | null = null;
    await act(async () => {
      firstAdded = await result.current.loadMore();
    });

    expect(firstAdded).toBe("c");
    expect(result.current.list).toMatchObject({ entries: ["a", "b", "c"], hasNextPage: false });
    expect(load).toHaveBeenLastCalledWith("test-token", { limit: PAGE_SIZE + 1, offset: 2 });
  });

  it("fails when the first page can't be loaded", async () => {
    const load = vi.fn().mockRejectedValue(new Error("down"));
    const { result } = renderPagedList(load, "test-token");

    await waitFor(() => expect(result.current.list.status).toBe("failed"));
  });

  it("keeps the entries and reports it when the next page can't be loaded", async () => {
    const load = vi
      .fn()
      .mockResolvedValueOnce(["a", "b", "c"])
      .mockRejectedValueOnce(new Error("down"));
    const { result } = renderPagedList(load, "test-token");
    await waitFor(() => expect(result.current.list.status).toBe("loaded"));

    let firstAdded: string | null = "unset";
    await act(async () => {
      firstAdded = await result.current.loadMore();
    });

    expect(firstAdded).toBeNull();
    expect(result.current.list).toMatchObject({
      entries: ["a", "b"],
      hasNextPage: true,
      more: "failed",
    });
  });

  it("starts again when the loader changes, ignoring a next page still on its way", async () => {
    let finishNextPage: (page: string[]) => void = () => {};
    const load = vi
      .fn()
      .mockResolvedValueOnce(["a", "b", "c"])
      .mockReturnValueOnce(new Promise<string[]>((resolve) => (finishNextPage = resolve)));
    const { result, rerender } = renderPagedList(load, "test-token");
    await waitFor(() => expect(result.current.list.status).toBe("loaded"));
    let nextPage: Promise<unknown> = Promise.resolve();
    act(() => {
      nextPage = result.current.loadMore();
    });

    rerender({ loader: vi.fn().mockResolvedValue(["x"]) });
    await waitFor(() => expect(result.current.list).toMatchObject({ entries: ["x"] }));
    await act(async () => {
      finishNextPage(["c"]);
      await nextPage;
    });

    expect(result.current.list).toMatchObject({ entries: ["x"], hasNextPage: false });
  });

  it("takes an entry off the list, so the next page is asked for from the new end", async () => {
    const load = vi.fn().mockResolvedValueOnce(["a", "b", "c"]).mockResolvedValueOnce(["c"]);
    const { result } = renderPagedList(load, "test-token");
    await waitFor(() => expect(result.current.list.status).toBe("loaded"));

    act(() => result.current.remove("a"));
    expect(result.current.list).toMatchObject({ entries: ["b"], hasNextPage: true });
    await act(async () => {
      await result.current.loadMore();
    });

    expect(load).toHaveBeenLastCalledWith("test-token", { limit: PAGE_SIZE + 1, offset: 1 });
    expect(result.current.list).toMatchObject({ entries: ["b", "c"] });
  });

  it("waits for a token before loading", () => {
    const load = vi.fn();
    const { result } = renderPagedList(load, null);

    expect(result.current.list.status).toBe("loading");
    expect(load).not.toHaveBeenCalled();
  });
});
