import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { ApiRequestError } from "@/lib/api";
import en from "@/core/i18n/catalogs/en";
import type { PermissionResponse, RoleResponse } from "@/core/permissions/types";

const auth = vi.hoisted(() => ({ token: "test-token" }));
vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: auth.token, user: null }) }));
const nav = vi.hoisted(() => ({ query: "id=7", push: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.query),
  usePathname: () => "/dashboard/permissions/roles/role",
  useRouter: () => ({ push: nav.push }),
}));
const client = vi.hoisted(() => ({
  getRole: vi.fn(),
  listPermissions: vi.fn(),
  setRolePermissions: vi.fn(),
  updateRoleDetails: vi.fn(),
  createRole: vi.fn(),
  deleteRole: vi.fn(),
  listRoleUserAssignments: vi.fn(),
  listRoleGroupAssignments: vi.fn(),
  revokeUserRoleAssignment: vi.fn(),
  revokeGroupRoleAssignment: vi.fn(),
}));
const checkPermissions = vi.hoisted(() => vi.fn());
vi.mock("@/core/permissions/client", () => client);
vi.mock("@/lib/permissions/client", () => ({ checkPermissions }));
vi.mock("@/core/audit/client", () => ({
  fetchAuditHistory: vi.fn().mockResolvedValue({ items: [], next_before_id: null }),
}));
vi.mock("@/core/plugins/context", () => ({ usePluginContext: () => ({ plugins: [] }) }));
const {
  getRole,
  listPermissions,
  setRolePermissions,
  updateRoleDetails,
  createRole,
  deleteRole,
  listRoleUserAssignments,
  listRoleGroupAssignments,
} = client;

import RolePage from "@/app/dashboard/permissions/roles/role/RolePage";

function permission(name: string, label: string): PermissionResponse {
  return {
    name,
    label,
    description: `${label}.`,
    category: "Users & access",
    risks: [],
    requires: [],
    scopes: ["global"],
  };
}

const ROLE: RoleResponse = {
  id: 7,
  name: "course_author",
  description: "Builds and publishes courses.",
  permissions: ["role.read"],
  is_builtin: false,
  is_default: false,
  user_count: 0,
  group_count: 0,
  risks: ["delegates_access"],
};

const SARA = {
  id: 4,
  user_id: 9,
  name: "Sara Ahmed",
  username: "sara",
  role_id: 7,
  role_name: "course_author",
  scope: "global",
  scope_object_id: null,
  assigned_at: "2026-10-20T09:00:00Z",
};

/** The checkbox of the permission labelled `label`, once the categories, which start collapsed, are expanded. */
async function findPermission(label: string, user: Pick<typeof userEvent, "click"> = userEvent) {
  const list = await screen.findByRole("region", { name: "Permissions" });
  for (const toggle of within(list).queryAllByRole("button", { expanded: false })) {
    await user.click(toggle);
  }
  return within(list).getByRole("checkbox", { name: label });
}

/** Answers every permission check as allowed, except `audit.read`. */
async function denyAuditRead(_token: string, checks: { permission: string }[]) {
  return checks.map(({ permission }) => permission !== "audit.read");
}

beforeEach(() => {
  vi.clearAllMocks();
  nav.query = "id=7";
  auth.token = "test-token";
  getRole.mockResolvedValue(ROLE);
  checkPermissions.mockResolvedValue([true, true, true, true, true, true, true, true]);
  listPermissions.mockResolvedValue([
    permission("role.read", "See roles"),
    permission("role.update", "Edit roles"),
  ]);
  listRoleUserAssignments.mockResolvedValue([]);
  listRoleGroupAssignments.mockResolvedValue([]);
  vi.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  vi.useRealTimers();
});

describe("RolePage", () => {
  it("shows the role's name as its heading, with its badge, description and risks", async () => {
    renderWithIntl(<RolePage />);

    expect(
      await screen.findByRole("heading", { level: 1, name: "Course author" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Custom")).toBeInTheDocument();
    expect(screen.getByText("Builds and publishes courses.")).toBeInTheDocument();
    expect(screen.getByText("Can give others access")).toBeInTheDocument();
    expect(getRole).toHaveBeenCalledWith("test-token", 7);
  });

  it("leads back to Roles, under Access & permissions", async () => {
    renderWithIntl(<RolePage />);

    const breadcrumb = await screen.findByRole("navigation", { name: "Breadcrumb" });
    expect(within(breadcrumb).getByText("Access & permissions")).not.toHaveAttribute("href");
    expect(within(breadcrumb).getByRole("link", { name: "Roles" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/roles",
    );
    expect(within(breadcrumb).getByText("Course author")).toHaveAttribute("aria-current", "page");
  });

  it("lists every permission with the role's own checked", async () => {
    renderWithIntl(<RolePage />);

    expect(await findPermission("See roles")).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Edit roles" })).not.toBeChecked();
    expect(listPermissions).toHaveBeenCalledTimes(1);
  });

  it("opens on the permissions, and shows who has the role on the other tab", async () => {
    listRoleUserAssignments.mockResolvedValue([SARA]);
    renderWithIntl(<RolePage />);

    const tabs = within(await screen.findByRole("tablist", { name: "Role sections" }));
    expect(tabs.getByRole("tab", { name: "Permissions" })).toHaveAttribute("aria-selected", "true");
    expect(listRoleUserAssignments).not.toHaveBeenCalled();

    await userEvent.click(tabs.getByRole("tab", { name: "Assignees" }));

    const panel = within(screen.getByRole("tabpanel", { name: "Assignees" }));
    expect(await panel.findByText("Sara Ahmed")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "See roles" })).not.toBeInTheDocument();
    expect(listRoleUserAssignments.mock.calls[0].slice(0, 2)).toEqual(["test-token", 7]);
  });

  it("keeps the permissions checked while the other tab is open", async () => {
    renderWithIntl(<RolePage />);

    await userEvent.click(await findPermission("Edit roles"));
    await userEvent.click(screen.getByRole("tab", { name: "Assignees" }));
    await userEvent.click(screen.getByRole("tab", { name: "Permissions" }));

    expect(await findPermission("Edit roles")).toBeChecked();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeEnabled();
  });

  it("opens another role on its permissions", async () => {
    const { rerender } = renderWithIntl(<RolePage />);
    await userEvent.click(await screen.findByRole("tab", { name: "Assignees" }));

    nav.query = "id=8";
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <RolePage />
      </NextIntlClientProvider>,
    );

    expect(await screen.findByRole("tab", { name: "Permissions" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("takes an open dialog away when the address changes to another role", async () => {
    getRole.mockImplementation(async (_token: string, id: number) =>
      id === 8 ? { ...ROLE, id: 8, name: "reviewer" } : ROLE,
    );
    const { rerender } = renderWithIntl(<RolePage />);
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();

    nav.query = "id=8";
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <RolePage />
      </NextIntlClientProvider>,
    );

    expect(await screen.findByRole("heading", { level: 1, name: "Reviewer" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("offers a History tab to someone who can read the audit log, showing the role's history", async () => {
    renderWithIntl(<RolePage />);

    await userEvent.click(await screen.findByRole("tab", { name: "History" }));

    const panel = within(screen.getByRole("tabpanel", { name: "History" }));
    expect(await panel.findByText("No changes recorded for this role yet.")).toBeInTheDocument();
  });

  it("offers no History tab to someone who cannot read the audit log", async () => {
    checkPermissions.mockImplementation(denyAuditRead);
    renderWithIntl(<RolePage />);

    await screen.findByRole("tab", { name: "Assignees" });
    await waitFor(() =>
      expect(checkPermissions).toHaveBeenCalledWith("test-token", [
        { permission: "audit.read", scope: "global" },
      ]),
    );
    await act(async () => {});

    expect(screen.queryByRole("tab", { name: "History" })).not.toBeInTheDocument();
  });

  it("offers no History tab on a built-in role", async () => {
    getRole.mockResolvedValue({ ...ROLE, is_builtin: true });
    renderWithIntl(<RolePage />);

    await screen.findByRole("tab", { name: "Assignees" });
    await waitFor(() =>
      expect(checkPermissions).toHaveBeenCalledWith("test-token", [
        { permission: "audit.read", scope: "global" },
      ]),
    );
    await act(async () => {});

    expect(screen.queryByRole("tab", { name: "History" })).not.toBeInTheDocument();
  });

  it("opens the permissions when the History tab it was on is taken away", async () => {
    const { rerender } = renderWithIntl(<RolePage />);
    await userEvent.click(await screen.findByRole("tab", { name: "History" }));

    checkPermissions.mockImplementation(denyAuditRead);
    auth.token = "new-token";
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <RolePage />
      </NextIntlClientProvider>,
    );

    await waitFor(() =>
      expect(screen.getByRole("tab", { name: "Permissions" })).toHaveAttribute(
        "aria-selected",
        "true",
      ),
    );
    expect(screen.queryByRole("tab", { name: "History" })).not.toBeInTheDocument();
  });

  it("shows a spinner while the permissions load", async () => {
    listPermissions.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<RolePage />);

    await screen.findByRole("heading", { level: 1, name: "Course author" });
    expect(screen.getByRole("status", { name: "Loading the permissions…" })).toBeInTheDocument();
  });

  it("can't save until a permission is checked or unchecked, nor once it is put back", async () => {
    renderWithIntl(<RolePage />);

    const save = await screen.findByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();
    await userEvent.click(await findPermission("Edit roles"));
    expect(save).toBeEnabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "Edit roles" }));
    expect(save).toBeDisabled();
  });

  it("saves every permission checked, keeping any no longer declared, and shows the saved role", async () => {
    getRole.mockResolvedValue({ ...ROLE, permissions: ["role.read", "retired.permission"] });
    setRolePermissions.mockResolvedValue({
      ...ROLE,
      permissions: ["role.read", "retired.permission", "role.update"],
      risks: ["delegates_access", "deletes"],
    });
    renderWithIntl(<RolePage />);

    await userEvent.click(await findPermission("Edit roles"));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(setRolePermissions).toHaveBeenCalledWith("test-token", 7, [
      "role.read",
      "retired.permission",
      "role.update",
    ]);
    expect(await screen.findByText("Can delete")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Edit roles" })).toBeChecked();
  });

  it("says the changes were saved, for a few seconds", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    setRolePermissions.mockResolvedValue({ ...ROLE, permissions: ["role.read", "role.update"] });
    renderWithIntl(<RolePage />);

    await user.click(await findPermission("Edit roles", user));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Saved");

    act(() => vi.advanceTimersByTime(3000));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("locks every permission while saving", async () => {
    let finishSaving: (role: RoleResponse) => void = () => {};
    setRolePermissions.mockReturnValue(
      new Promise<RoleResponse>((resolve) => {
        finishSaving = resolve;
      }),
    );
    renderWithIntl(<RolePage />);

    await userEvent.click(await findPermission("Edit roles"));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));

    for (const checkbox of screen.getAllByRole("checkbox")) expect(checkbox).toBeDisabled();
    await act(async () => finishSaving({ ...ROLE, permissions: ["role.read", "role.update"] }));
    expect(screen.getByRole("checkbox", { name: "Edit roles" })).toBeEnabled();
  });

  it("ignores a save that finishes after another role was opened", async () => {
    let finishSaving: (role: RoleResponse) => void = () => {};
    setRolePermissions.mockReturnValue(
      new Promise<RoleResponse>((resolve) => {
        finishSaving = resolve;
      }),
    );
    const { rerender } = renderWithIntl(<RolePage />);
    await userEvent.click(await findPermission("Edit roles"));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));

    getRole.mockResolvedValue({ ...ROLE, id: 8, name: "reviewer" });
    nav.query = "id=8";
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <RolePage />
      </NextIntlClientProvider>,
    );
    expect(await screen.findByRole("heading", { level: 1, name: "Reviewer" })).toBeInTheDocument();
    await act(async () => finishSaving({ ...ROLE, permissions: ["role.read", "role.update"] }));

    expect(screen.getByRole("heading", { level: 1, name: "Reviewer" })).toBeInTheDocument();
    expect(await findPermission("Edit roles")).not.toBeChecked();
  });

  it("says so when saving fails, keeping what was checked", async () => {
    setRolePermissions.mockRejectedValue(new Error("network down"));
    renderWithIntl(<RolePage />);

    await userEvent.click(await findPermission("Edit roles"));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(
      await screen.findByText("Couldn't save the permissions. Try again."),
    ).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Edit roles" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeEnabled();
  });

  it("edits the role's name and description, keeping unsaved permission changes", async () => {
    updateRoleDetails.mockResolvedValue({
      ...ROLE,
      name: "Reviewer",
      description: "Reviews work.",
    });
    renderWithIntl(<RolePage />);

    await userEvent.click(await findPermission("Edit roles"));
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "Reviewer");
    await userEvent.clear(screen.getByLabelText("Description"));
    await userEvent.type(screen.getByLabelText("Description"), "Reviews work.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(updateRoleDetails).toHaveBeenCalledWith("test-token", 7, {
      name: "Reviewer",
      description: "Reviews work.",
    });
    expect(await screen.findByRole("heading", { level: 1, name: "Reviewer" })).toBeInTheDocument();
    expect(screen.getByText("Reviews work.")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Edit roles" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeEnabled();
  });

  it("asks once what the user may do with this role, and once whether they may read its history", async () => {
    renderWithIntl(<RolePage />);

    await screen.findByRole("heading", { level: 1, name: "Course author" });
    expect(checkPermissions).toHaveBeenCalledTimes(2);
    expect(checkPermissions).toHaveBeenCalledWith("test-token", [
      { permission: "audit.read", scope: "global" },
    ]);
    expect(checkPermissions).toHaveBeenCalledWith("test-token", [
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

  it("links to assigning this role to someone who may", async () => {
    renderWithIntl(<RolePage />);

    expect(await screen.findByRole("link", { name: "Assign role" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/assign?role=7",
    );
  });

  it("offers no Assign role on a role everyone already gets", async () => {
    getRole.mockResolvedValue({ ...ROLE, is_default: true });
    renderWithIntl(<RolePage />);

    await screen.findByRole("heading", { level: 1, name: "Course author" });
    expect(screen.queryByRole("link", { name: "Assign role" })).not.toBeInTheDocument();
  });

  it("offers no Assign role to someone who may not assign this role", async () => {
    checkPermissions.mockResolvedValue([true, true, true, true, true, false, true, true]);
    renderWithIntl(<RolePage />);

    await screen.findByRole("heading", { level: 1, name: "Course author" });
    expect(screen.queryByRole("link", { name: "Assign role" })).not.toBeInTheDocument();
  });

  it("offers Revoke on the assignees to someone who may take this role away", async () => {
    listRoleUserAssignments.mockResolvedValue([SARA]);
    renderWithIntl(<RolePage />);

    await userEvent.click(await screen.findByRole("tab", { name: "Assignees" }));

    expect(
      await screen.findByRole("button", { name: "Revoke role from Sara Ahmed" }),
    ).toBeInTheDocument();
  });

  it("offers no Revoke to someone who may not take this role away", async () => {
    listRoleUserAssignments.mockResolvedValue([SARA]);
    checkPermissions.mockResolvedValue([true, true, true, true, false]);
    renderWithIntl(<RolePage />);

    await userEvent.click(await screen.findByRole("tab", { name: "Assignees" }));

    await screen.findByText("Sara Ahmed");
    expect(screen.queryByRole("button", { name: /Revoke/ })).not.toBeInTheDocument();
  });

  it("offers no changes to someone who may not change this role", async () => {
    checkPermissions.mockResolvedValue([true, true, true, false]);
    renderWithIntl(<RolePage />);

    expect(await findPermission("Edit roles")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  });

  it.each([
    ["create", [false, true, true, true]],
    ["change", [true, false, true, true]],
  ])("offers no Duplicate to someone who may not %s roles everywhere", async (_, answers) => {
    checkPermissions.mockResolvedValue(answers);
    renderWithIntl(<RolePage />);

    await screen.findByRole("heading", { level: 1, name: "Course author" });
    expect(screen.queryByRole("button", { name: "Duplicate" })).not.toBeInTheDocument();
  });

  it("offers no Delete to someone who may not delete this role", async () => {
    checkPermissions.mockResolvedValue([true, true, false, true]);
    renderWithIntl(<RolePage />);

    await screen.findByRole("heading", { level: 1, name: "Course author" });
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("duplicates the role and opens the duplicate", async () => {
    createRole.mockResolvedValue({ ...ROLE, id: 9, name: "Course author duplicate" });
    renderWithIntl(<RolePage />);

    await userEvent.click(await screen.findByRole("button", { name: "Duplicate" }));
    expect(screen.getByRole("radio", { name: "A duplicate of another role" })).toBeChecked();
    await userEvent.type(screen.getByLabelText("Name"), "Course author duplicate");
    await userEvent.click(await screen.findByRole("button", { name: "Create" }));

    expect(createRole).toHaveBeenCalledWith("test-token", {
      name: "Course author duplicate",
      description: "Builds and publishes courses.",
      duplicate_of: 7,
    });
    expect(nav.push).toHaveBeenCalledWith("/dashboard/permissions/roles/role?id=9");
  });

  it("deletes the role once confirmed and goes back to Roles", async () => {
    deleteRole.mockResolvedValue(undefined);
    renderWithIntl(<RolePage />);

    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete Course author?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    expect(deleteRole).toHaveBeenCalledWith("test-token", 7);
    expect(nav.push).toHaveBeenCalledWith("/dashboard/permissions/roles");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("lets nobody change a built-in role's permissions", async () => {
    getRole.mockResolvedValue({ ...ROLE, is_builtin: true });
    renderWithIntl(<RolePage />);

    expect(await findPermission("Edit roles")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Duplicate" })).toBeInTheDocument();
  });

  it("says so when there is no such role", async () => {
    getRole.mockRejectedValue(
      new ApiRequestError({ message: "Role not found: 7", fieldErrors: {} }, 404),
    );
    renderWithIntl(<RolePage />);

    expect(await screen.findByText("This role doesn't exist.")).toBeInTheDocument();
  });

  it("asks for nothing when the address names no role", async () => {
    nav.query = "id=abc";
    renderWithIntl(<RolePage />);

    expect(await screen.findByText("This role doesn't exist.")).toBeInTheDocument();
    expect(getRole).not.toHaveBeenCalled();
    expect(checkPermissions).not.toHaveBeenCalled();
  });

  it("says so when the role can't be loaded", async () => {
    getRole.mockRejectedValue(new Error("network down"));
    renderWithIntl(<RolePage />);

    expect(await screen.findByText("Couldn't load the role. Try again later.")).toBeInTheDocument();
  });
});
