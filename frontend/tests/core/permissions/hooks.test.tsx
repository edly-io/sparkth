import type { FormEvent } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { listPermissions } from "@/core/permissions/client";
import {
  useFocusByKey,
  useFormSubmit,
  useGroupAccess,
  useLoadById,
  useOptionFilter,
  usePagedList,
  usePermissionList,
  useRoleAccess,
} from "@/core/permissions/hooks";
import type { PermissionResponse } from "@/core/permissions/types";
import { checkPermissions } from "@/lib/permissions/client";
import { ApiRequestError } from "@/lib/api";
import { answerPermissionChecks } from "@/tests/permissions";

vi.mock("@/core/permissions/client", () => ({ listPermissions: vi.fn() }));
vi.mock("@/lib/permissions/client", () => ({ checkPermissions: vi.fn() }));
vi.mock("@/core/users/client", () => ({ listUsers: vi.fn() }));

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
    scopes: ["global"],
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
      { permission: "user.read", scope: "user" },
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

const GROUP_ACCESS_ALLOWED = {
  canEdit: true,
  canDelete: true,
  canRemoveMembers: true,
  canAddMembers: true,
  canRevokeRoles: true,
  canAssignRoles: true,
  canReadHistory: true,
} satisfies ReturnType<typeof useGroupAccess>;

describe("useGroupAccess", () => {
  it("asks once about changing and deleting the group named, its members, its roles and its history", async () => {
    answerPermissionChecks();

    const { result } = renderHook(() => useGroupAccess("tok", 5));

    await waitFor(() => expect(result.current).toEqual(GROUP_ACCESS_ALLOWED));
    expect(mockChecks).toHaveBeenCalledTimes(1);
    expect(mockChecks).toHaveBeenCalledWith("tok", [
      { permission: "group.update", scope: "group", scopeObjectId: "5" },
      { permission: "group.delete", scope: "group", scopeObjectId: "5" },
      { permission: "group.member.remove", scope: "group", scopeObjectId: "5" },
      { permission: "group.member.add", scope: "group", scopeObjectId: "5" },
      { permission: "user.read", scope: "user" },
      { permission: "role.revoke", scope: "role" },
      { permission: "role.assign", scope: "role" },
      { permission: "audit.read", scope: "global" },
    ]);
  });

  it.each([
    ["group.update", "canEdit"],
    ["group.delete", "canDelete"],
    ["group.member.remove", "canRemoveMembers"],
    ["group.member.add", "canAddMembers"],
    ["role.revoke", "canRevokeRoles"],
    ["role.assign", "canAssignRoles"],
    ["audit.read", "canReadHistory"],
  ] as const)("turns off only its own answer without %s", async (permission, answer) => {
    answerPermissionChecks([permission]);

    const { result } = renderHook(() => useGroupAccess("tok", 5));

    await waitFor(() =>
      expect(result.current).toEqual({ ...GROUP_ACCESS_ALLOWED, [answer]: false }),
    );
  });

  it("can't add members or assign roles without reading users, and nothing else changes", async () => {
    answerPermissionChecks(["user.read"]);

    const { result } = renderHook(() => useGroupAccess("tok", 5));

    await waitFor(() =>
      expect(result.current).toEqual({
        ...GROUP_ACCESS_ALLOWED,
        canAddMembers: false,
        canAssignRoles: false,
      }),
    );
  });

  it("allows nothing until the answer arrives", () => {
    mockChecks.mockReturnValue(new Promise(() => {}));

    const { result } = renderHook(() => useGroupAccess("tok", 5));

    expect(Object.values(result.current)).toEqual(Array(7).fill(false));
  });

  it("asks nothing without a token", () => {
    const { result } = renderHook(() => useGroupAccess(null, 5));

    expect(Object.values(result.current)).toEqual(Array(7).fill(false));
    expect(mockChecks).not.toHaveBeenCalled();
  });

  it("asks nothing without a group", () => {
    answerPermissionChecks();

    const { result } = renderHook(() => useGroupAccess("tok", null));

    expect(Object.values(result.current)).toEqual(Array(7).fill(false));
    expect(mockChecks).not.toHaveBeenCalled();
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
    expect(load).toHaveBeenCalledWith("test-token", { limit: PAGE_SIZE + 1, offset: 0 }, []);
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
    expect(load).toHaveBeenLastCalledWith("test-token", { limit: PAGE_SIZE + 1, offset: 2 }, [
      "a",
      "b",
    ]);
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

    expect(load).toHaveBeenLastCalledWith("test-token", { limit: PAGE_SIZE + 1, offset: 1 }, ["b"]);
    expect(result.current.list).toMatchObject({ entries: ["b", "c"] });
  });

  it("loads again from the start when reloadKey changes", async () => {
    const load = vi.fn().mockResolvedValueOnce(["a"]).mockResolvedValueOnce(["a", "b"]);
    const { result, rerender } = renderHook(
      ({ reloadKey }) => usePagedList("test-token", load, PAGE_SIZE, reloadKey),
      { initialProps: { reloadKey: 0 } },
    );
    await waitFor(() => expect(result.current.list).toMatchObject({ entries: ["a"] }));

    rerender({ reloadKey: 1 });

    await waitFor(() => expect(result.current.list).toMatchObject({ entries: ["a", "b"] }));
    expect(load).toHaveBeenLastCalledWith("test-token", { limit: PAGE_SIZE + 1, offset: 0 }, []);
  });

  it("waits for a token before loading", () => {
    const load = vi.fn();
    const { result } = renderPagedList(load, null);

    expect(result.current.list.status).toBe("loading");
    expect(load).not.toHaveBeenCalled();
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

describe("useFormSubmit", () => {
  const NAME_TAKEN = "That name is taken.";
  const submitEvent = () => ({ preventDefault: vi.fn() }) as unknown as FormEvent;

  it("runs the save instead of submitting the page, and reports nothing when it succeeds", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const event = submitEvent();
    const { result } = renderHook(() => useFormSubmit(NAME_TAKEN));

    await act(() => result.current.handleSubmit(save)(event));

    expect(event.preventDefault).toHaveBeenCalled();
    expect(save).toHaveBeenCalled();
    expect(result.current).toMatchObject({ nameError: undefined, failed: false });
  });

  it("is submitting while the save runs, and stays so once it succeeds", async () => {
    let finish = () => {};
    const save = () => new Promise<void>((resolve) => (finish = resolve));
    const { result } = renderHook(() => useFormSubmit(NAME_TAKEN));

    let submitted: Promise<void> = Promise.resolve();
    act(() => {
      submitted = result.current.handleSubmit(save)(submitEvent());
    });
    expect(result.current.submitting).toBe(true);

    await act(async () => {
      finish();
      await submitted;
    });
    expect(result.current.submitting).toBe(true);
  });

  it("puts the taken-name message under the name when the name is taken", async () => {
    const save = vi
      .fn()
      .mockRejectedValue(new ApiRequestError({ message: "taken", fieldErrors: {} }, 409));
    const { result } = renderHook(() => useFormSubmit(NAME_TAKEN));

    await act(() => result.current.handleSubmit(save)(submitEvent()));

    expect(result.current).toMatchObject({
      submitting: false,
      nameError: NAME_TAKEN,
      failed: false,
    });
  });

  it("reports and logs any other failure", async () => {
    const logError = vi.spyOn(console, "error").mockImplementation(() => {});
    const failure = new Error("boom");
    const { result } = renderHook(() => useFormSubmit(NAME_TAKEN));

    await act(() => result.current.handleSubmit(() => Promise.reject(failure))(submitEvent()));

    expect(result.current).toMatchObject({
      submitting: false,
      nameError: undefined,
      failed: true,
    });
    expect(logError).toHaveBeenCalledWith("Saving the form failed:", failure);
  });

  it.each([
    ["a taken name", new ApiRequestError({ message: "taken", fieldErrors: {} }, 409)],
    ["any other failure", new Error("boom")],
  ])("clears %s when submitting again", async (_, failure) => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { result } = renderHook(() => useFormSubmit(NAME_TAKEN));

    await act(() => result.current.handleSubmit(() => Promise.reject(failure))(submitEvent()));
    await act(() => result.current.handleSubmit(() => Promise.resolve())(submitEvent()));

    expect(result.current).toMatchObject({ nameError: undefined, failed: false });
  });
});

type Course = { id: number; title: string };

const load = vi.fn<(token: string, id: number) => Promise<Course>>();

function renderLoader(token: string | null, id: number | null) {
  return renderHook(({ token, id }) => useLoadById(token, id, load, "course"), {
    initialProps: { token, id },
  });
}

describe("useLoadById", () => {
  beforeEach(() => {
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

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
    ["has an id nothing can have", 422],
    ["is refused to the signed-in user", 403],
  ])("is missing, and logs nothing, when the item %s", async (_, status) => {
    load.mockRejectedValue(new ApiRequestError({ message: "no", fieldErrors: {} }, status));
    const { result } = renderLoader("test-token", 4);

    await waitFor(() => expect(result.current.state).toEqual({ status: "missing" }));
    expect(console.error).not.toHaveBeenCalled();
  });

  it("fails, and logs the error under the item's name, when loading fails any other way", async () => {
    const error = new Error("boom");
    load.mockRejectedValue(error);
    const { result } = renderLoader("test-token", 4);

    await waitFor(() => expect(result.current.state).toEqual({ status: "failed" }));
    expect(console.error).toHaveBeenCalledWith("Loading course 4 failed:", error);
  });

  it("loads again when the id changes, ignoring an answer for the last id", async () => {
    let finishFirst: (course: Course) => void = () => {};
    load.mockImplementationOnce(() => new Promise((resolve) => (finishFirst = resolve)));
    load.mockResolvedValueOnce({ id: 5, title: "Biology" });
    const { result, rerender } = renderLoader("test-token", 4);

    rerender({ token: "test-token", id: 5 });
    expect(result.current.state).toEqual({ status: "loading" });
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

  it("loads again when the token changes", async () => {
    load.mockResolvedValue({ id: 4, title: "Algebra" });
    const { result, rerender } = renderLoader("test-token", 4);
    await waitFor(() => expect(result.current.state.status).toBe("loaded"));

    rerender({ token: "other-token", id: 4 });

    await waitFor(() => expect(load).toHaveBeenCalledWith("other-token", 4));
  });

  it("ignores, and does not log, a failure for the last id", async () => {
    let failFirst: (error: Error) => void = () => {};
    load.mockImplementationOnce(() => new Promise((_, reject) => (failFirst = reject)));
    load.mockResolvedValueOnce({ id: 5, title: "Biology" });
    const { result, rerender } = renderLoader("test-token", 4);

    rerender({ token: "test-token", id: 5 });
    await waitFor(() => expect(result.current.state.status).toBe("loaded"));
    await act(async () => failFirst(new Error("boom")));

    expect(result.current.state.status).toBe("loaded");
    expect(console.error).not.toHaveBeenCalled();
  });
});

/** Shows the given rows, with buttons that ask for focus on them. */
function FocusTargets({ shown }: { shown: string[] }) {
  const { getRef, focus } = useFocusByKey();
  return (
    <>
      {shown.map((key) => (
        <p key={key} ref={getRef(key)} tabIndex={-1}>
          {key}
        </p>
      ))}
      <button onClick={() => focus("first")}>Focus first</button>
      <button onClick={() => focus("second")}>Focus second</button>
      <button onClick={() => focus("missing")}>Focus missing</button>
    </>
  );
}

describe("useFocusByKey", () => {
  it("moves focus to the element shown under the key asked for", async () => {
    render(<FocusTargets shown={["first", "second"]} />);

    await userEvent.click(screen.getByRole("button", { name: "Focus second" }));

    expect(screen.getByText("second")).toHaveFocus();
  });

  it("moves focus to the same element again when asked again", async () => {
    render(<FocusTargets shown={["first", "second"]} />);

    await userEvent.click(screen.getByRole("button", { name: "Focus first" }));
    screen.getByRole("button", { name: "Focus second" }).focus();
    await userEvent.click(screen.getByRole("button", { name: "Focus first" }));

    expect(screen.getByText("first")).toHaveFocus();
  });

  it("leaves focus alone for a key nothing is shown under, also one that went away", async () => {
    const { rerender } = render(<FocusTargets shown={["first", "second"]} />);
    rerender(<FocusTargets shown={["first"]} />);

    await userEvent.click(screen.getByRole("button", { name: "Focus second" }));
    expect(screen.getByRole("button", { name: "Focus second" })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Focus missing" }));
    expect(screen.getByRole("button", { name: "Focus missing" })).toHaveFocus();
  });
});
