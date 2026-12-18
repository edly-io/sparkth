import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import userEvent from "@testing-library/user-event";
import en from "@/core/i18n/catalogs/en";
import { renderWithIntl } from "@/tests/intl";
import { ApiRequestError } from "@/lib/api";
import { HISTORY_PAGE_SIZE } from "@/core/permissions/components/ui/AuditHistory";
import { GROUPS_PATH } from "@/core/permissions/paths";
import type { GroupResponse } from "@/core/permissions/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const nav = vi.hoisted(() => ({ query: "id=5", push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.query),
  useRouter: () => ({ push: nav.push, replace: nav.replace }),
}));
const client = vi.hoisted(() => ({
  getGroup: vi.fn(),
  updateGroup: vi.fn(),
  deleteGroup: vi.fn(),
  listGroupMembers: vi.fn(),
  removeGroupMember: vi.fn(),
  addGroupMembers: vi.fn(),
  listGroupRoles: vi.fn(),
  revokeGroupRoleAssignment: vi.fn(),
}));
vi.mock("@/core/permissions/client", () => client);
const {
  getGroup,
  updateGroup,
  deleteGroup,
  listGroupMembers,
  removeGroupMember,
  addGroupMembers,
  listGroupRoles,
  revokeGroupRoleAssignment,
} = client;
const listUsers = vi.hoisted(() => vi.fn());
vi.mock("@/core/users/client", () => ({ listUsers }));
const checkPermissions = vi.hoisted(() => vi.fn());
vi.mock("@/lib/permissions/client", () => ({ checkPermissions }));
const fetchAuditHistory = vi.hoisted(() => vi.fn());
vi.mock("@/core/audit/client", () => ({ fetchAuditHistory }));

import GroupPage from "@/app/dashboard/permissions/groups/group/GroupPage";

const reviewers: GroupResponse = {
  id: 5,
  name: "Reviewers",
  description: "Check courses before release.",
  member_count: 2,
  role_count: 0,
};

const SARA = {
  user_id: 3,
  name: "Sara Ahmed",
  username: "sara",
  added_at: "2026-10-20T09:00:00Z",
};

const COURSE_EDITOR = {
  id: 9,
  group_id: 5,
  group_name: "Reviewers",
  role_id: 3,
  role_name: "course_editor",
  scope: "global",
  scope_object_id: null,
  assigned_at: "2026-10-20T09:00:00Z",
};

beforeEach(() => {
  vi.clearAllMocks();
  nav.query = "id=5";
  checkPermissions.mockResolvedValue([true, true, true, true, true, true, true, true]);
  listGroupMembers.mockResolvedValue([]);
  listGroupRoles.mockResolvedValue([]);
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("GroupPage", () => {
  it("shows the group named in the address, under a link back to the groups", async () => {
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    expect(await screen.findByRole("heading", { level: 1, name: "Reviewers" })).toBeInTheDocument();
    expect(screen.getByText("Check courses before release.")).toBeInTheDocument();
    expect(getGroup).toHaveBeenCalledWith("test-token", 5);
    const breadcrumb = screen.getByRole("navigation");
    expect(within(breadcrumb).getByRole("link", { name: "Groups" })).toHaveAttribute(
      "href",
      GROUPS_PATH,
    );
    expect(within(breadcrumb).getByText("Reviewers")).toHaveAttribute("aria-current", "page");
  });

  it("shows no group and no note while the group loads", () => {
    getGroup.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<GroupPage />);

    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it.each([
    ["there is no such group", 404],
    ["the caller may not read the group", 403],
  ])("says the group doesn't exist when %s", async (_, status) => {
    getGroup.mockRejectedValue(
      new ApiRequestError({ message: "refused", fieldErrors: {} }, status),
    );
    renderWithIntl(<GroupPage />);

    expect(await screen.findByText("This group doesn't exist.")).toBeInTheDocument();
    expect(console.error).not.toHaveBeenCalled();
  });

  it("says so, without asking for a group, when the address names none", async () => {
    nav.query = "id=abc";
    renderWithIntl(<GroupPage />);

    expect(await screen.findByText("This group doesn't exist.")).toBeInTheDocument();
    expect(getGroup).not.toHaveBeenCalled();
    expect(checkPermissions).not.toHaveBeenCalled();
  });

  it("says so when loading the group fails", async () => {
    getGroup.mockRejectedValue(new Error("boom"));
    renderWithIntl(<GroupPage />);

    expect(
      await screen.findByText("Couldn't load the group. Try again later."),
    ).toBeInTheDocument();
    expect(console.error).toHaveBeenCalled();
  });

  it("asks whether the signed-in user may change and delete this group, change its members, give or take roles and read its history", async () => {
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    await screen.findByRole("heading", { level: 1, name: "Reviewers" });
    expect(checkPermissions).toHaveBeenCalledWith("test-token", [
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

  it("offers Edit and Delete group only to those who may", async () => {
    checkPermissions.mockResolvedValue([true, false, false, false, false, false, false, true]);
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    expect(await screen.findByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("renames the group and shows its new name", async () => {
    getGroup.mockResolvedValue(reviewers);
    updateGroup.mockResolvedValue({ ...reviewers, name: "Course reviewers" });
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "Course reviewers");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: "Course reviewers" }),
    ).toBeInTheDocument();
    expect(updateGroup).toHaveBeenCalledWith("test-token", 5, { name: "Course reviewers" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("asks before deleting, saying what the group has, then goes back to the groups", async () => {
    getGroup.mockResolvedValue(reviewers);
    deleteGroup.mockResolvedValue(undefined);
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    const dialog = screen.getByRole("dialog", { name: "Delete Reviewers?" });
    expect(dialog).toHaveTextContent(
      "This group has 2 members and no roles. This can't be undone.",
    );
    expect(deleteGroup).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    expect(deleteGroup).toHaveBeenCalledWith("test-token", 5);
    expect(nav.push).toHaveBeenCalledWith(GROUPS_PATH);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("stays on the group, with the reason, when deleting fails", async () => {
    getGroup.mockResolvedValue(reviewers);
    deleteGroup.mockRejectedValue(new Error("boom"));
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));

    expect(await screen.findByText("Couldn't delete the group. Try again.")).toBeInTheDocument();
    expect(nav.push).not.toHaveBeenCalled();
  });

  it.each([
    ["no members or roles", 0, 0, "This group has no members or roles. This can't be undone."],
    ["roles but no members", 0, 1, "This group has no members and 1 role. This can't be undone."],
  ])("says so before deleting a group with %s", async (_case, members, roles, text) => {
    getGroup.mockResolvedValue({ ...reviewers, member_count: members, role_count: roles });
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));

    expect(screen.getByRole("dialog", { name: "Delete Reviewers?" })).toHaveTextContent(text);
  });

  it("says the members lose the group's roles when it has both", async () => {
    getGroup.mockResolvedValue({ ...reviewers, role_count: 1 });
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));

    expect(screen.getByRole("dialog")).toHaveTextContent(
      "This group has 2 members and 1 role. Its members will lose the roles it gives them. This can't be undone.",
    );
  });

  it("offers neither Edit nor Delete until it knows the user may", async () => {
    checkPermissions.mockReturnValue(new Promise(() => {}));
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    await screen.findByRole("heading", { level: 1, name: "Reviewers" });
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("keeps the dialog open and the old name when saving fails", async () => {
    getGroup.mockResolvedValue(reviewers);
    updateGroup.mockRejectedValue(new Error("boom"));
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    await userEvent.type(screen.getByLabelText("Name"), " 2");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't save the group. Try again.",
    );
    // The open dialog hides the page behind it from assistive technology.
    expect(
      screen.getByRole("heading", { level: 1, name: "Reviewers", hidden: true }),
    ).toBeInTheDocument();
  });

  it("leaves another group alone when a save finishes after that group opened", async () => {
    const authors = { ...reviewers, id: 6, name: "Authors" };
    getGroup.mockImplementation(async (_token: string, id: number) =>
      id === 6 ? authors : reviewers,
    );
    let finishSave = (_group: GroupResponse) => {};
    updateGroup.mockReturnValue(new Promise((resolve) => (finishSave = resolve)));
    const view = renderWithIntl(<GroupPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    await userEvent.type(screen.getByLabelText("Name"), " 2");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    nav.query = "id=6";
    // A bare provider, as renderWithIntl renders, so the page stays mounted and renders again.
    view.rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <GroupPage />
      </NextIntlClientProvider>,
    );
    await screen.findByRole("heading", { level: 1, name: "Authors", hidden: true });
    await act(async () => finishSave({ ...reviewers, name: "Reviewers 2" }));

    expect(
      screen.getByRole("heading", { level: 1, name: "Authors", hidden: true }),
    ).toBeInTheDocument();
  });

  it("opens on the tab the address names", async () => {
    nav.query = "id=5&tab=roles";
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    expect(await screen.findByRole("tab", { name: "Roles (0)" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("names the tab opened in the address, so a reload stays on it", async () => {
    nav.query = "id=5&tab=roles";
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("tab", { name: "Members (2)" }));

    expect(nav.replace).toHaveBeenLastCalledWith(
      "/dashboard/permissions/groups/group?id=5&tab=members",
      { scroll: false },
    );
  });

  it("opens on Members when the address names a tab it doesn't have", async () => {
    nav.query = "id=5&tab=nope";
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    expect(await screen.findByRole("tab", { name: "Members (2)" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("shows the group's members on a tab that says how many there are", async () => {
    getGroup.mockResolvedValue(reviewers);
    listGroupMembers.mockResolvedValue([SARA]);
    renderWithIntl(<GroupPage />);

    const tabs = await screen.findByRole("tablist", { name: "Group sections" });
    expect(within(tabs).getByRole("tab", { name: "Members (2)" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    const table = await screen.findByRole("table", { name: "Members" });
    expect(within(table).getByRole("row", { name: /Sara Ahmed/ })).toBeInTheDocument();
    expect(listGroupMembers).toHaveBeenCalledWith("test-token", 5, expect.anything());
  });

  it("takes an open dialog away when the address changes to another group", async () => {
    const authors = { ...reviewers, id: 6, name: "Authors" };
    getGroup.mockImplementation(async (_token: string, id: number) =>
      id === 6 ? authors : reviewers,
    );
    const view = renderWithIntl(<GroupPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();

    nav.query = "id=6";
    view.rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <GroupPage />
      </NextIntlClientProvider>,
    );

    expect(await screen.findByRole("heading", { level: 1, name: "Authors" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("offers no Remove to someone who may not remove members", async () => {
    checkPermissions.mockResolvedValue([true, true, false]);
    getGroup.mockResolvedValue(reviewers);
    listGroupMembers.mockResolvedValue([SARA]);
    renderWithIntl(<GroupPage />);

    await screen.findByRole("row", { name: /Sara Ahmed/ });
    expect(screen.queryByRole("button", { name: /^Remove/ })).not.toBeInTheDocument();
  });

  it("counts one member fewer once a member is removed", async () => {
    getGroup.mockResolvedValue(reviewers);
    listGroupMembers.mockResolvedValue([SARA]);
    removeGroupMember.mockResolvedValue(undefined);
    renderWithIntl(<GroupPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Remove Sara Ahmed from Reviewers" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));

    expect(await screen.findByRole("tab", { name: "Members (1)" })).toBeInTheDocument();
    expect(removeGroupMember).toHaveBeenCalledWith("test-token", 5, 3);
  });

  it.each([
    ["may not add members", [true, true, true, false, true, true, true, true]],
    ["may not find users", [true, true, true, true, false, true, true, true]],
  ])("offers no Add members to someone who %s", async (_case, answers) => {
    checkPermissions.mockResolvedValue(answers);
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    await screen.findByRole("heading", { level: 1, name: "Reviewers" });
    expect(screen.queryByRole("button", { name: "Add members" })).not.toBeInTheDocument();
  });

  it("explains the members beside Add members, already while they load", async () => {
    getGroup.mockResolvedValue(reviewers);
    listGroupMembers.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<GroupPage />);

    const intro = await screen.findByText(
      "Members get every role this group has, and lose them as soon as they are removed from the group.",
    );
    expect(intro.parentElement).toContainElement(
      screen.getByRole("button", { name: "Add members" }),
    );
    expect(screen.getByRole("status", { name: "Loading the members…" })).toBeInTheDocument();
  });

  it("adds the users picked, then shows the members and their count again", async () => {
    getGroup
      .mockResolvedValueOnce(reviewers)
      .mockResolvedValueOnce({ ...reviewers, member_count: 3 });
    listGroupMembers.mockResolvedValueOnce([]).mockResolvedValue([SARA]);
    listUsers.mockResolvedValue([
      { id: 3, name: "Sara Ahmed", username: "sara", email: "sara@example.com" },
    ]);
    addGroupMembers.mockResolvedValue([SARA]);
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("button", { name: "Add members" }));
    const dialog = screen.getByRole("dialog", { name: "Add members to Reviewers" });
    await userEvent.type(within(dialog).getByRole("combobox", { name: "Find users" }), "sa");
    await userEvent.click(await within(dialog).findByRole("option", { name: /Sara Ahmed/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));

    expect(addGroupMembers).toHaveBeenCalledWith("test-token", 5, [3]);
    expect(await screen.findByRole("tab", { name: "Members (3)" })).toBeInTheDocument();
    expect(await screen.findByRole("row", { name: /Sara Ahmed/ })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("shows the group's roles on a tab that says how many there are", async () => {
    getGroup.mockResolvedValue({ ...reviewers, role_count: 1 });
    listGroupRoles.mockResolvedValue([COURSE_EDITOR]);
    renderWithIntl(<GroupPage />);

    expect(await screen.findByRole("tab", { name: "Members (2)" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Roles (1)" }));

    expect(await screen.findByRole("link", { name: "Course editor" })).toBeInTheDocument();
    expect(listGroupRoles).toHaveBeenCalledWith("test-token", 5, expect.anything());
  });

  it("offers no Revoke to someone who may not revoke roles", async () => {
    checkPermissions.mockResolvedValue([true, true, true, true, true, false, true, true]);
    getGroup.mockResolvedValue({ ...reviewers, role_count: 1 });
    listGroupRoles.mockResolvedValue([COURSE_EDITOR]);
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("tab", { name: "Roles (1)" }));

    expect(await screen.findByRole("link", { name: "Course editor" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Revoke/ })).not.toBeInTheDocument();
  });

  it("counts one role fewer once a role is revoked", async () => {
    getGroup.mockResolvedValue({ ...reviewers, role_count: 1 });
    listGroupRoles.mockResolvedValue([COURSE_EDITOR]);
    revokeGroupRoleAssignment.mockResolvedValue(undefined);
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("tab", { name: "Roles (1)" }));
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Revoke Course editor (Whole platform) from Reviewers",
      }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

    expect(await screen.findByRole("tab", { name: "Roles (0)" })).toBeInTheDocument();
    expect(revokeGroupRoleAssignment).toHaveBeenCalledWith("test-token", 3, 9);
  });

  it("offers Assign role on the Roles tab, opening the Assign role page with this group picked", async () => {
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("tab", { name: "Roles (0)" }));

    expect(await screen.findByRole("link", { name: "Assign role" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/assign?group=5",
    );
  });

  it("explains the roles beside Assign role, already while they load", async () => {
    getGroup.mockResolvedValue(reviewers);
    listGroupRoles.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("tab", { name: "Roles (0)" }));

    const intro = await screen.findByText(
      "Every member of this group has these roles, in the place shown.",
    );
    expect(intro.parentElement).toContainElement(screen.getByRole("link", { name: "Assign role" }));
    expect(screen.getByRole("status", { name: "Loading the roles…" })).toBeInTheDocument();
  });

  it.each([
    ["may not assign roles", [true, true, true, true, true, true, false, true]],
    ["may not find users", [true, true, true, true, false, true, true, true]],
  ])("offers no Assign role to someone who %s", async (_case, answers) => {
    checkPermissions.mockResolvedValue(answers);
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("tab", { name: "Roles (0)" }));

    expect(await screen.findByText("This group has no roles yet.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Assign role" })).not.toBeInTheDocument();
  });

  it("shows the group's history on a History tab", async () => {
    getGroup.mockResolvedValue(reviewers);
    fetchAuditHistory.mockResolvedValue({
      items: [
        {
          id: 1,
          category: "group",
          action: "member_added",
          occurred_at: "2026-12-01T09:30:00Z",
          outcome: "success",
          source: "rest",
          actor_type: "user",
          actor_id: "1",
          actor_label: "Alice",
          target_type: "group",
          target_id: "5",
          target_label: "Reviewers",
          old_values: null,
          new_values: { user_id: 9 },
        },
      ],
      next_before_id: null,
    });
    renderWithIntl(<GroupPage />);

    await userEvent.click(await screen.findByRole("tab", { name: "History" }));

    expect(await screen.findByRole("list", { name: "Group history" })).toHaveTextContent(
      "Alice added a member",
    );
    expect(fetchAuditHistory).toHaveBeenCalledWith(
      "test-token",
      "group",
      "5",
      {},
      HISTORY_PAGE_SIZE + 1,
      undefined,
    );
  });

  it("offers no History tab to someone who may not read the audit log", async () => {
    checkPermissions.mockResolvedValue([true, true, true, true, true, true, true, false]);
    getGroup.mockResolvedValue(reviewers);
    renderWithIntl(<GroupPage />);

    expect(await screen.findByRole("tab", { name: "Roles (0)" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "History" })).not.toBeInTheDocument();
  });
});
