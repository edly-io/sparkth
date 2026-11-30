import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";

import { listPermissions } from "@/core/permissions/client";
import { usePermissionList, useRoleAccess } from "@/core/permissions/hooks";
import type { PermissionResponse } from "@/core/permissions/types";
import { checkPermissions } from "@/lib/permissions/client";

vi.mock("@/core/permissions/client", () => ({ listPermissions: vi.fn() }));
vi.mock("@/lib/permissions/client", () => ({ checkPermissions: vi.fn() }));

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

describe("useRoleAccess", () => {
  it("asks once about creating roles and changing or deleting the role named", async () => {
    mockChecks.mockResolvedValue([true, true, true, true]);

    const { result } = renderHook(() => useRoleAccess("tok", 7));

    await waitFor(() =>
      expect(result.current).toEqual({ canCreate: true, canChange: true, canDelete: true }),
    );
    expect(mockChecks).toHaveBeenCalledTimes(1);
    expect(mockChecks).toHaveBeenCalledWith("tok", [
      { permission: "role.create", scope: "global" },
      { permission: "role.update", scope: "global" },
      { permission: "role.delete", scope: "role", scopeObjectId: "7" },
      { permission: "role.update", scope: "role", scopeObjectId: "7" },
    ]);
  });

  it("asks about creating and deleting roles in general when no role is named", async () => {
    mockChecks.mockResolvedValue([true, true, true]);

    const { result } = renderHook(() => useRoleAccess("tok"));

    await waitFor(() =>
      expect(result.current).toEqual({ canCreate: true, canChange: false, canDelete: true }),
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

    expect(result.current).toEqual({ canCreate: false, canChange: false, canDelete: false });
  });
});
