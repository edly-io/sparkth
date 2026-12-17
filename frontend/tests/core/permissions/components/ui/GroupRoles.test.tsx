import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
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
        await screen.findByRole("button", { name: "Revoke Role 1 from Reviewers" }),
      );

      const dialog = screen.getByRole("dialog", { name: "Revoke Role 1 from Reviewers?" });
      expect(dialog).toHaveTextContent(
        "Members of Reviewers will no longer have this role at: Whole platform. This takes effect right away.",
      );
      await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
      expect(revokeGroupRoleAssignment).not.toHaveBeenCalled();
      expect(screen.getByRole("row", { name: /Role 1 / })).toBeInTheDocument();
    });

    it("revokes the role, drops its row, tells the page and moves focus to the next row", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(2));
      revokeGroupRoleAssignment.mockResolvedValue(undefined);
      const onRevoked = vi.fn();
      renderRoles({ canRevoke: true, onRevoked });

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke Role 1 from Reviewers" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      expect(await screen.findByRole("row", { name: /Role 2 / })).toHaveFocus();
      expect(revokeGroupRoleAssignment).toHaveBeenCalledWith("test-token", 101, 1);
      expect(screen.queryByRole("row", { name: /Role 1 / })).not.toBeInTheDocument();
      expect(onRevoked).toHaveBeenCalledTimes(1);
    });

    it("drops the row all the same when the role was already revoked", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(2));
      revokeGroupRoleAssignment.mockRejectedValue(
        new ApiRequestError({ message: "gone", fieldErrors: {} }, 404),
      );
      const onRevoked = vi.fn();
      renderRoles({ canRevoke: true, onRevoked });

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke Role 1 from Reviewers" }),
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
        await screen.findByRole("button", { name: "Revoke Role 1 from Reviewers" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      expect(await screen.findByText("Couldn't revoke the role. Try again.")).toBeInTheDocument();
      expect(screen.getByRole("row", { name: /Role 1 /, hidden: true })).toBeInTheDocument();
      expect(onRevoked).not.toHaveBeenCalled();
    });

    it("says the group has no roles once the last is revoked, and moves focus there", async () => {
      listGroupRoles.mockResolvedValue(groupRoles(1));
      revokeGroupRoleAssignment.mockResolvedValue(undefined);
      renderRoles({ canRevoke: true, roleCount: 1 });

      await userEvent.click(
        await screen.findByRole("button", { name: "Revoke Role 1 from Reviewers" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Revoke" }));

      expect(await screen.findByText("This group has no roles yet.")).toHaveFocus();
    });
  });
});
