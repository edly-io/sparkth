import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import en from "@/core/i18n/catalogs/en";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { ApiRequestError } from "@/lib/api";
import { getRolePath } from "@/core/permissions/paths";
import type { GroupRoleAssignmentResponse } from "@/core/permissions/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const client = vi.hoisted(() => ({
  listGroupRoles: vi.fn(),
  revokeGroupRoleAssignment: vi.fn(),
}));
vi.mock("@/core/permissions/client", () => client);
const { listGroupRoles, revokeGroupRoleAssignment } = client;

import { GROUP_ROLES_PAGE_SIZE, GroupRoles } from "@/core/permissions/components/ui/GroupRoles";

/** The group's role assignment `id`, of the role `role_<id>` with id `100 + id`, held globally. */
function groupRole(id: number): GroupRoleAssignmentResponse {
  return {
    id,
    group_id: 5,
    group_name: "Reviewers",
    role_id: 100 + id,
    role_name: `role_${id}`,
    scope: "global",
    scope_object_id: null,
    assigned_at: "2026-10-20T09:00:00Z",
  };
}

function groupRoles(count: number, firstId = 1): GroupRoleAssignmentResponse[] {
  return Array.from({ length: count }, (_, index) => groupRole(firstId + index));
}

const PROPS = {
  groupId: 5,
  roleCount: 2,
  canRevoke: false,
  onRevoked: vi.fn(),
};

function renderRoles(props: Partial<typeof PROPS> = {}) {
  return renderWithIntl(<GroupRoles {...PROPS} {...props} />);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("GroupRoles", () => {
  it("lists each role with a link to it, where it applies and since when", async () => {
    listGroupRoles.mockResolvedValue([
      { ...groupRole(1), role_name: "course_editor", scope: "group", scope_object_id: "5" },
    ]);
    renderRoles({ roleCount: 1 });

    const table = await screen.findByRole("table", { name: "Roles" });
    const row = within(table).getByRole("row", { name: /Course editor/ });
    expect(within(row).getByRole("link", { name: "Course editor" })).toHaveAttribute(
      "href",
      getRolePath(101),
    );
    expect(within(row).getByText("Group")).toBeInTheDocument();
    expect(within(row).getByText("group:5")).toBeInTheDocument();
    expect(within(row).getByText("Oct 20, 2026")).toBeInTheDocument();
  });

  it("asks for the group's first page, one more than it shows", async () => {
    listGroupRoles.mockResolvedValue(groupRoles(2));
    renderRoles();

    await screen.findByRole("table", { name: "Roles" });
    expect(listGroupRoles).toHaveBeenCalledWith("test-token", 5, {
      limit: GROUP_ROLES_PAGE_SIZE + 1,
      offset: 0,
    });
  });

  it("says it is loading until the roles arrive", () => {
    listGroupRoles.mockReturnValue(new Promise(() => {}));
    renderRoles();

    expect(screen.getByRole("status", { name: "Loading the roles…" })).toBeInTheDocument();
  });

  it("says so when the group has no roles", async () => {
    listGroupRoles.mockResolvedValue([]);
    renderRoles({ roleCount: 0 });

    expect(await screen.findByText("This group has no roles yet.")).toBeInTheDocument();
    expect(
      screen.getByText("Every member of this group has these roles, in the place shown."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("says so when the roles can't be loaded", async () => {
    listGroupRoles.mockRejectedValue(new Error("boom"));
    renderRoles();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the roles. Try again later.",
    );
  });

  it("shows a page, says how many of all that is, and shows the next on asking", async () => {
    listGroupRoles
      .mockResolvedValueOnce(groupRoles(GROUP_ROLES_PAGE_SIZE + 1))
      .mockResolvedValueOnce(groupRoles(2, GROUP_ROLES_PAGE_SIZE + 1));
    renderRoles({ roleCount: 52 });

    expect(await screen.findByText("Showing 50 of 52 roles")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));

    expect(await screen.findByRole("row", { name: /Role 51/ })).toHaveFocus();
    expect(listGroupRoles).toHaveBeenLastCalledWith("test-token", 5, {
      limit: GROUP_ROLES_PAGE_SIZE + 1,
      offset: GROUP_ROLES_PAGE_SIZE,
    });
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  });

  it("offers no more when every role is shown", async () => {
    listGroupRoles.mockResolvedValue(groupRoles(2));
    renderRoles();

    await screen.findByRole("table", { name: "Roles" });
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
    expect(screen.getByText("Showing 2 of 2 roles")).toBeInTheDocument();
  });

  it("keeps the roles shown and says so when more can't be loaded", async () => {
    listGroupRoles
      .mockResolvedValueOnce(groupRoles(GROUP_ROLES_PAGE_SIZE + 1))
      .mockRejectedValueOnce(new Error("boom"));
    renderRoles({ roleCount: 52 });

    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load more. Try again.");
    expect(screen.getByRole("row", { name: /Role 1 / })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show more" })).toBeInTheDocument();
  });

  it("moves focus once for each page it adds, and leaves it alone otherwise", async () => {
    listGroupRoles
      .mockResolvedValueOnce(groupRoles(GROUP_ROLES_PAGE_SIZE + 1))
      .mockResolvedValueOnce(groupRoles(GROUP_ROLES_PAGE_SIZE + 1, GROUP_ROLES_PAGE_SIZE + 1))
      .mockResolvedValueOnce(groupRoles(1, 2 * GROUP_ROLES_PAGE_SIZE + 1));
    const view = renderRoles({ roleCount: 101 });

    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));
    expect(await screen.findByRole("row", { name: /Role 51 / })).toHaveFocus();
    screen.getByRole("button", { name: "Show more" }).focus();
    // A bare provider, as renderWithIntl renders, so the list stays mounted and renders again.
    view.rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <GroupRoles {...PROPS} roleCount={102} />
      </NextIntlClientProvider>,
    );
    expect(screen.getByRole("button", { name: "Show more" })).toHaveFocus();

    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(await screen.findByRole("row", { name: /Role 101 / })).toHaveFocus();
  });

  it("counts a single role as one role", async () => {
    listGroupRoles.mockResolvedValue(groupRoles(1));
    renderRoles({ roleCount: 1 });

    expect(await screen.findByText("Showing 1 of 1 role")).toBeInTheDocument();
  });

  describe("revoking a role", () => {
    it("offers no Revoke to someone who may not revoke roles", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(2));
      renderRoles();

      await screen.findByRole("table", { name: "Roles" });
      expect(screen.queryByRole("button", { name: /Revoke/ })).not.toBeInTheDocument();
      expect(screen.queryByRole("columnheader", { name: "Actions" })).not.toBeInTheDocument();
    });

    it("asks before revoking, naming the role, the group and where it applies", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(2));
      renderRoles({ canRevoke: true });

      await userEvent.click(
        await screen.findByRole("button", {
          name: "Revoke Role 1 (Whole platform) from Reviewers",
        }),
      );

      const dialog = screen.getByRole("dialog", { name: "Revoke Role 1 from Reviewers?" });
      expect(dialog).toHaveTextContent(
        "Members of Reviewers will no longer have this role at: Whole platform. This takes effect right away.",
      );
      await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
      expect(revokeGroupRoleAssignment).not.toHaveBeenCalled();
      expect(screen.getByRole("row", { name: /Role 1 / })).toBeInTheDocument();
    });

    it("tells apart one role held on two objects, by the object's id", async () => {
      listGroupRoles.mockResolvedValue([
        { ...groupRole(1), scope: "group", scope_object_id: "5" },
        { ...groupRole(2), role_name: "role_1", scope: "group", scope_object_id: "6" },
      ]);
      renderRoles({ canRevoke: true });

      await screen.findByRole("button", { name: "Revoke Role 1 (Group · 5) from Reviewers" });
      await userEvent.click(
        screen.getByRole("button", { name: "Revoke Role 1 (Group · 6) from Reviewers" }),
      );

      expect(screen.getByRole("dialog")).toHaveTextContent(
        "Members of Reviewers will no longer have this role at: Group · 6.",
      );
    });

    it("revokes the role, drops its row, tells the page and moves focus to the next row", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(2));
      revokeGroupRoleAssignment.mockResolvedValue(undefined);
      const onRevoked = vi.fn();
      renderRoles({ canRevoke: true, onRevoked });

      await userEvent.click(
        await screen.findByRole("button", {
          name: "Revoke Role 1 (Whole platform) from Reviewers",
        }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      expect(await screen.findByRole("row", { name: /Role 2 / })).toHaveFocus();
      expect(revokeGroupRoleAssignment).toHaveBeenCalledWith("test-token", 101, 1);
      expect(screen.queryByRole("row", { name: /Role 1 / })).not.toBeInTheDocument();
      expect(onRevoked).toHaveBeenCalledTimes(1);
    });

    it("moves focus to the row before when the last row is revoked, also when that row had focus already", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(3));
      revokeGroupRoleAssignment.mockResolvedValue(undefined);
      renderRoles({ canRevoke: true, roleCount: 3 });

      await userEvent.click(
        await screen.findByRole("button", {
          name: "Revoke Role 1 (Whole platform) from Reviewers",
        }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));
      expect(await screen.findByRole("row", { name: /Role 2 / })).toHaveFocus();
      await userEvent.click(
        screen.getByRole("button", { name: "Revoke Role 3 (Whole platform) from Reviewers" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      expect(screen.getByRole("row", { name: /Role 2 / })).toHaveFocus();
    });

    it("says it is revoking while the role is revoked", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(2));
      revokeGroupRoleAssignment.mockReturnValue(new Promise(() => {}));
      renderRoles({ canRevoke: true });

      await userEvent.click(
        await screen.findByRole("button", {
          name: "Revoke Role 1 (Whole platform) from Reviewers",
        }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      expect(await screen.findByRole("button", { name: "Revoking..." })).toBeDisabled();
    });

    it("drops the row all the same when the role was already revoked", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(2));
      revokeGroupRoleAssignment.mockRejectedValue(
        new ApiRequestError({ message: "gone", fieldErrors: {} }, 404),
      );
      const onRevoked = vi.fn();
      renderRoles({ canRevoke: true, onRevoked });

      await userEvent.click(
        await screen.findByRole("button", {
          name: "Revoke Role 1 (Whole platform) from Reviewers",
        }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      await waitFor(() =>
        expect(screen.queryByRole("row", { name: /Role 1 / })).not.toBeInTheDocument(),
      );
      expect(onRevoked).toHaveBeenCalledTimes(1);
    });

    it("keeps the row and says so when revoking fails", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(2));
      revokeGroupRoleAssignment.mockRejectedValue(new Error("boom"));
      const onRevoked = vi.fn();
      renderRoles({ canRevoke: true, onRevoked });

      await userEvent.click(
        await screen.findByRole("button", {
          name: "Revoke Role 1 (Whole platform) from Reviewers",
        }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      expect(await screen.findByText("Couldn't revoke the role. Try again.")).toBeInTheDocument();
      expect(screen.getByRole("row", { name: /Role 1 /, hidden: true })).toBeInTheDocument();
      expect(onRevoked).not.toHaveBeenCalled();
    });

    it("keeps the row and gives the server's reason when revoking is refused", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(2));
      revokeGroupRoleAssignment.mockRejectedValue(
        new ApiRequestError({ message: "You may not revoke this role.", fieldErrors: {} }, 403),
      );
      const onRevoked = vi.fn();
      renderRoles({ canRevoke: true, onRevoked });

      await userEvent.click(
        await screen.findByRole("button", {
          name: "Revoke Role 1 (Whole platform) from Reviewers",
        }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      expect(await screen.findByText("You may not revoke this role.")).toBeInTheDocument();
      expect(screen.getByRole("row", { name: /Role 1 /, hidden: true })).toBeInTheDocument();
      expect(onRevoked).not.toHaveBeenCalled();
    });

    it("says the group has no roles once the last is revoked, and moves focus there", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(1));
      revokeGroupRoleAssignment.mockResolvedValue(undefined);
      renderRoles({ canRevoke: true, roleCount: 1 });

      await userEvent.click(
        await screen.findByRole("button", {
          name: "Revoke Role 1 (Whole platform) from Reviewers",
        }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      expect(await screen.findByText("This group has no roles yet.")).toHaveFocus();
    });

    it("offers more, focused, not the empty message, when the rows shown are gone but more remain", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(GROUP_ROLES_PAGE_SIZE + 1));
      revokeGroupRoleAssignment.mockResolvedValue(undefined);
      renderRoles({ canRevoke: true, roleCount: 51 });
      await screen.findByRole("table", { name: "Roles" });

      // Plain clicks: a full page of rows goes through the dialog, which is slow with userEvent.
      for (let id = 1; id <= GROUP_ROLES_PAGE_SIZE; id++) {
        fireEvent.click(
          screen.getByRole("button", { name: `Revoke Role ${id} (Whole platform) from Reviewers` }),
        );
        fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
        await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      }

      expect(screen.getByRole("button", { name: "Show more" })).toHaveFocus();
      expect(screen.queryByText("This group has no roles yet.")).not.toBeInTheDocument();
    }, 30000);
  });
});
