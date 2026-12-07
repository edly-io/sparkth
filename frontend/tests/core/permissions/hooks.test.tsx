import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";

import { listPermissions } from "@/core/permissions/client";
import {
  useOptionFilter,
  usePagedList,
  usePermissionList,
  useIdParam,
  useRoleAccess,
  useUserSearch,
} from "@/core/permissions/hooks";
import type { PermissionResponse } from "@/core/permissions/types";
import { listUsers } from "@/core/users/client";
import { checkPermissions } from "@/lib/permissions/client";

vi.mock("@/core/permissions/client", () => ({ listPermissions: vi.fn() }));
vi.mock("@/lib/permissions/client", () => ({ checkPermissions: vi.fn() }));
vi.mock("@/core/users/client", () => ({ listUsers: vi.fn() }));
const nav = vi.hoisted(() => ({ query: "" }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(nav.query) }));

const mockChecks = vi.mocked(checkPermissions);
const mockListPermissions = vi.mocked(listPermissions);

beforeEach(() => {
  vi.clearAllMocks();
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

describe("useRoleAccess", () => {
  it("asks once about creating roles and changing, deleting, taking away or assigning the role named", async () => {
    mockChecks.mockResolvedValue([true, true, true, true, true, true, true, true]);

    const { result } = renderHook(() => useRoleAccess("tok", 7));

    await waitFor(() =>
      expect(result.current).toEqual({
        canCreate: true,
        canChange: true,
        canDelete: true,
        canRevoke: true,
        canAssign: true,
      }),
    );
    expect(mockChecks).toHaveBeenCalledTimes(1);
    expect(mockChecks).toHaveBeenCalledWith("tok", [
      { permission: "role.create", scope: "global" },
      { permission: "role.update", scope: "global" },
      { permission: "role.delete", scope: "role", scopeObjectId: "7" },
      { permission: "role.update", scope: "role", scopeObjectId: "7" },
      { permission: "role.revoke", scope: "role", scopeObjectId: "7" },
      { permission: "role.assign", scope: "role", scopeObjectId: "7" },
      { permission: "user.read", scope: "global" },
      { permission: "group.read", scope: "group" },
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
        canAssign: false,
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

  it("can't assign the role named without reading users, as the Assign role page needs", async () => {
    mockChecks.mockResolvedValue([true, true, true, true, true, true, false, true]);

    const { result } = renderHook(() => useRoleAccess("tok", 7));

    await waitFor(() => expect(result.current.canRevoke).toBe(true));
    expect(result.current.canAssign).toBe(false);
  });

  it("allows nothing until the answer arrives", () => {
    mockChecks.mockReturnValue(new Promise(() => {}));

    const { result } = renderHook(() => useRoleAccess("tok", 7));

    expect(result.current).toEqual({
      canCreate: false,
      canChange: false,
      canDelete: false,
      canRevoke: false,
      canAssign: false,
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
