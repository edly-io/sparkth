import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import userEvent from "@testing-library/user-event";
import en from "@/core/i18n/catalogs/en";
import { renderWithIntl } from "@/tests/intl";
import type { GroupMemberResponse } from "@/core/permissions/types";

// The signed-in user is Person 2.
vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token", user: { id: 2 } }) }));
const client = vi.hoisted(() => ({ listGroupMembers: vi.fn(), removeGroupMember: vi.fn() }));
vi.mock("@/core/permissions/client", () => client);
const { listGroupMembers, removeGroupMember } = client;

import {
  GROUP_MEMBERS_PAGE_SIZE,
  GroupMembers,
} from "@/core/permissions/components/ui/GroupMembers";

function member(id: number): GroupMemberResponse {
  return {
    user_id: id,
    name: `Person ${id}`,
    username: `person${id}`,
    added_at: "2026-10-20T09:00:00Z",
  };
}

function members(count: number, firstId = 1): GroupMemberResponse[] {
  return Array.from({ length: count }, (_, index) => member(firstId + index));
}

const PROPS = {
  groupId: 5,
  groupName: "Reviewers",
  memberCount: 2,
  canRemove: false,
  onRemoved: vi.fn(),
  reloadKey: 0,
};

function renderMembers(props: Partial<typeof PROPS> = {}) {
  return renderWithIntl(<GroupMembers {...PROPS} {...props} />);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("GroupMembers", () => {
  it("loads the members again when reloadKey changes", async () => {
    listGroupMembers.mockResolvedValueOnce(members(1)).mockResolvedValueOnce(members(2));
    const { rerender } = renderMembers({ reloadKey: 0 });
    expect(await screen.findByRole("row", { name: /Person 1/ })).toBeInTheDocument();

    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <GroupMembers {...PROPS} reloadKey={1} />
      </NextIntlClientProvider>,
    );

    expect(await screen.findByRole("row", { name: /Person 2/ })).toBeInTheDocument();
  });

  it("lists each member with their username and when they were added", async () => {
    listGroupMembers.mockResolvedValue(members(2));
    renderMembers();

    const table = await screen.findByRole("table", { name: "Members" });
    const row = within(table).getByRole("row", { name: /Person 1/ });
    expect(within(row).getByText("@person1")).toBeInTheDocument();
    expect(within(row).getByText("Oct 20, 2026")).toBeInTheDocument();
    expect(within(table).getByRole("row", { name: /Person 2/ })).toBeInTheDocument();
  });

  it("asks for the group's first page, one more than it shows", async () => {
    listGroupMembers.mockResolvedValue(members(2));
    renderMembers();

    await screen.findByRole("table", { name: "Members" });
    expect(listGroupMembers).toHaveBeenCalledWith("test-token", 5, {
      limit: GROUP_MEMBERS_PAGE_SIZE + 1,
      offset: 0,
    });
  });

  it("says it is loading until the members arrive", () => {
    listGroupMembers.mockReturnValue(new Promise(() => {}));
    renderMembers();

    expect(screen.getByRole("status", { name: "Loading the members…" })).toBeInTheDocument();
  });

  it("says so when the group has no members", async () => {
    listGroupMembers.mockResolvedValue([]);
    renderMembers({ memberCount: 0 });

    expect(await screen.findByText("This group has no members yet.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("says so when the members can't be loaded", async () => {
    listGroupMembers.mockRejectedValue(new Error("boom"));
    renderMembers();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the members. Try again later.",
    );
  });

  it("offers no more when every member is shown", async () => {
    listGroupMembers.mockResolvedValue(members(2));
    renderMembers();

    await screen.findByRole("table", { name: "Members" });
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
    expect(screen.getByText("Showing 2 of 2 members")).toBeInTheDocument();
  });

  it("counts a single member as one member", async () => {
    listGroupMembers.mockResolvedValue(members(1));
    renderMembers({ memberCount: 1 });

    expect(await screen.findByText("Showing 1 of 1 member")).toBeInTheDocument();
  });

  it("shows a page, says how many of all that is, and shows the next on asking", async () => {
    listGroupMembers
      .mockResolvedValueOnce(members(GROUP_MEMBERS_PAGE_SIZE + 1))
      .mockResolvedValueOnce(members(2, GROUP_MEMBERS_PAGE_SIZE + 1));
    renderMembers({ memberCount: 52 });

    expect(await screen.findByText("Showing 50 of 52 members")).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Person 51/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));

    const firstAdded = await screen.findByRole("row", { name: /Person 51/ });
    expect(firstAdded).toHaveFocus();
    expect(screen.getByRole("row", { name: /Person 52/ })).toBeInTheDocument();
    expect(listGroupMembers).toHaveBeenLastCalledWith("test-token", 5, {
      limit: GROUP_MEMBERS_PAGE_SIZE + 1,
      offset: GROUP_MEMBERS_PAGE_SIZE,
    });
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  });

  it("keeps the members shown and says so when more can't be loaded", async () => {
    listGroupMembers
      .mockResolvedValueOnce(members(GROUP_MEMBERS_PAGE_SIZE + 1))
      .mockRejectedValueOnce(new Error("boom"));
    renderMembers({ memberCount: 52 });

    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load more. Try again.");
    expect(screen.getByRole("row", { name: /Person 1 / })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show more" })).toBeInTheDocument();
  });

  it("moves focus once for each page it adds, and leaves it alone otherwise", async () => {
    listGroupMembers
      .mockResolvedValueOnce(members(GROUP_MEMBERS_PAGE_SIZE + 1))
      .mockResolvedValueOnce(members(GROUP_MEMBERS_PAGE_SIZE + 1, GROUP_MEMBERS_PAGE_SIZE + 1))
      .mockResolvedValueOnce(members(1, 2 * GROUP_MEMBERS_PAGE_SIZE + 1));
    const view = renderMembers({ memberCount: 101 });

    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));
    expect(await screen.findByRole("row", { name: /Person 51 / })).toHaveFocus();
    screen.getByRole("button", { name: "Show more" }).focus();
    // A bare provider, as renderWithIntl renders, so the list stays mounted and renders again.
    view.rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <GroupMembers {...PROPS} memberCount={102} />
      </NextIntlClientProvider>,
    );
    expect(screen.getByRole("button", { name: "Show more" })).toHaveFocus();

    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(await screen.findByRole("row", { name: /Person 101 / })).toHaveFocus();
  });

  describe("removing a member", () => {
    it("offers no Remove to someone who may not remove members", async () => {
      listGroupMembers.mockResolvedValue(members(2));
      renderMembers();

      await screen.findByRole("table", { name: "Members" });
      expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
      expect(screen.queryByRole("columnheader", { name: "Actions" })).not.toBeInTheDocument();
    });

    it("asks before removing, naming the member and the group", async () => {
      listGroupMembers.mockResolvedValue(members(2));
      renderMembers({ canRemove: true });

      await userEvent.click(
        await screen.findByRole("button", { name: "Remove Person 1 from Reviewers" }),
      );

      const dialog = screen.getByRole("dialog", { name: "Remove Person 1 from Reviewers?" });
      expect(dialog).toHaveTextContent(
        "Person 1 will lose the roles this group gives them. This takes effect right away.",
      );
      expect(removeGroupMember).not.toHaveBeenCalled();
    });

    it("warns when the member being removed is the signed-in user, and not otherwise", async () => {
      listGroupMembers.mockResolvedValue(members(2));
      renderMembers({ canRemove: true });
      const warning =
        "This is your own membership. You may lose the roles that let you manage this group.";

      await userEvent.click(
        await screen.findByRole("button", { name: "Remove Person 2 from Reviewers" }),
      );
      expect(screen.getByRole("dialog")).toHaveTextContent(warning);
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

      await userEvent.click(screen.getByRole("button", { name: "Remove Person 1 from Reviewers" }));
      expect(screen.getByRole("dialog")).not.toHaveTextContent(warning);
    });

    it("removes no one when the question is cancelled", async () => {
      listGroupMembers.mockResolvedValue(members(2));
      renderMembers({ canRemove: true });

      await userEvent.click(
        await screen.findByRole("button", { name: "Remove Person 1 from Reviewers" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

      expect(removeGroupMember).not.toHaveBeenCalled();
      expect(screen.getByRole("row", { name: /Person 1 / })).toBeInTheDocument();
    });

    it("removes the member, drops their row, tells the page and moves focus to the next row", async () => {
      listGroupMembers.mockResolvedValue(members(2));
      removeGroupMember.mockResolvedValue(undefined);
      const onRemoved = vi.fn();
      renderMembers({ canRemove: true, onRemoved });

      await userEvent.click(
        await screen.findByRole("button", { name: "Remove Person 1 from Reviewers" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Remove" }));

      expect(await screen.findByRole("row", { name: /Person 2 / })).toHaveFocus();
      expect(removeGroupMember).toHaveBeenCalledWith("test-token", 5, 1);
      expect(screen.queryByRole("row", { name: /Person 1 / })).not.toBeInTheDocument();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(onRemoved).toHaveBeenCalledTimes(1);
    });

    it("moves focus to the row before when the last row is removed, also when that row had focus already", async () => {
      listGroupMembers.mockResolvedValue(members(3));
      removeGroupMember.mockResolvedValue(undefined);
      renderMembers({ canRemove: true, memberCount: 3 });

      await userEvent.click(
        await screen.findByRole("button", { name: "Remove Person 1 from Reviewers" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Remove" }));
      expect(await screen.findByRole("row", { name: /Person 2 / })).toHaveFocus();
      await userEvent.click(screen.getByRole("button", { name: "Remove Person 3 from Reviewers" }));
      await userEvent.click(screen.getByRole("button", { name: "Remove" }));

      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      expect(screen.getByRole("row", { name: /Person 2 / })).toHaveFocus();
    });

    it("keeps the row and says so when removing fails", async () => {
      listGroupMembers.mockResolvedValue(members(2));
      removeGroupMember.mockRejectedValue(new Error("boom"));
      const onRemoved = vi.fn();
      renderMembers({ canRemove: true, onRemoved });

      await userEvent.click(
        await screen.findByRole("button", { name: "Remove Person 1 from Reviewers" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Remove" }));

      expect(await screen.findByText("Couldn't remove the member. Try again.")).toBeInTheDocument();
      expect(screen.getByRole("row", { name: /Person 1 /, hidden: true })).toBeInTheDocument();
      expect(onRemoved).not.toHaveBeenCalled();
    });

    it("says the group has no members once the last is removed, and moves focus there", async () => {
      listGroupMembers.mockResolvedValue(members(1));
      removeGroupMember.mockResolvedValue(undefined);
      renderMembers({ canRemove: true, memberCount: 1 });

      await userEvent.click(
        await screen.findByRole("button", { name: "Remove Person 1 from Reviewers" }),
      );
      await userEvent.click(screen.getByRole("button", { name: "Remove" }));

      expect(await screen.findByText("This group has no members yet.")).toHaveFocus();
    });

    it("offers more, focused, not the empty message, when the rows shown are gone but more remain", async () => {
      listGroupMembers.mockResolvedValue(members(GROUP_MEMBERS_PAGE_SIZE + 1));
      removeGroupMember.mockResolvedValue(undefined);
      renderMembers({ canRemove: true, memberCount: 51 });
      await screen.findByRole("table", { name: "Members" });

      // Plain clicks: a full page of rows goes through the dialog, which is slow with userEvent.
      for (let id = 1; id <= GROUP_MEMBERS_PAGE_SIZE; id++) {
        fireEvent.click(screen.getByRole("button", { name: `Remove Person ${id} from Reviewers` }));
        fireEvent.click(screen.getByRole("button", { name: "Remove" }));
        await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      }

      expect(screen.getByRole("button", { name: "Show more" })).toHaveFocus();
      expect(screen.queryByText("This group has no members yet.")).not.toBeInTheDocument();
    }, 30000);
  });
});
