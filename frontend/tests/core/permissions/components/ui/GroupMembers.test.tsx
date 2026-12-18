import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import userEvent from "@testing-library/user-event";
import en from "@/core/i18n/catalogs/en";
import { renderWithIntl } from "@/tests/intl";
import type { GroupMemberResponse } from "@/core/permissions/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const listGroupMembers = vi.hoisted(() => vi.fn());
vi.mock("@/core/permissions/client", () => ({ listGroupMembers }));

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

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("GroupMembers", () => {
  it("lists each member with their username and when they were added", async () => {
    listGroupMembers.mockResolvedValue(members(2));
    renderWithIntl(<GroupMembers groupId={5} memberCount={2} />);

    const table = await screen.findByRole("table", { name: "Members" });
    const row = within(table).getByRole("row", { name: /Person 1/ });
    expect(within(row).getByText("@person1")).toBeInTheDocument();
    expect(within(row).getByText("Oct 20, 2026")).toBeInTheDocument();
    expect(within(table).getByRole("row", { name: /Person 2/ })).toBeInTheDocument();
  });

  it("asks for the group's first page, one more than it shows", async () => {
    listGroupMembers.mockResolvedValue(members(2));
    renderWithIntl(<GroupMembers groupId={5} memberCount={2} />);

    await screen.findByRole("table", { name: "Members" });
    expect(listGroupMembers).toHaveBeenCalledWith("test-token", 5, {
      limit: GROUP_MEMBERS_PAGE_SIZE + 1,
      offset: 0,
    });
  });

  it("says it is loading until the members arrive", () => {
    listGroupMembers.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<GroupMembers groupId={5} memberCount={2} />);

    expect(screen.getByRole("status", { name: "Loading the members…" })).toBeInTheDocument();
  });

  it("says so when the group has no members", async () => {
    listGroupMembers.mockResolvedValue([]);
    renderWithIntl(<GroupMembers groupId={5} memberCount={0} />);

    expect(await screen.findByText("This group has no members yet.")).toBeInTheDocument();
    expect(screen.getByText("Members get every role this group has.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("says so when the members can't be loaded", async () => {
    listGroupMembers.mockRejectedValue(new Error("boom"));
    renderWithIntl(<GroupMembers groupId={5} memberCount={2} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the members. Try again later.",
    );
  });

  it("offers no more when every member is shown", async () => {
    listGroupMembers.mockResolvedValue(members(2));
    renderWithIntl(<GroupMembers groupId={5} memberCount={2} />);

    await screen.findByRole("table", { name: "Members" });
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
    expect(screen.getByText("Showing 2 of 2 members")).toBeInTheDocument();
  });

  it("counts a single member as one member", async () => {
    listGroupMembers.mockResolvedValue(members(1));
    renderWithIntl(<GroupMembers groupId={5} memberCount={1} />);

    expect(await screen.findByText("Showing 1 of 1 member")).toBeInTheDocument();
  });

  it("shows a page, says how many of all that is, and shows the next on asking", async () => {
    listGroupMembers
      .mockResolvedValueOnce(members(GROUP_MEMBERS_PAGE_SIZE + 1))
      .mockResolvedValueOnce(members(2, GROUP_MEMBERS_PAGE_SIZE + 1));
    renderWithIntl(<GroupMembers groupId={5} memberCount={52} />);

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
    renderWithIntl(<GroupMembers groupId={5} memberCount={52} />);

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
    const view = renderWithIntl(<GroupMembers groupId={5} memberCount={101} />);

    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));
    expect(await screen.findByRole("row", { name: /Person 51 / })).toHaveFocus();
    screen.getByRole("button", { name: "Show more" }).focus();
    // A bare provider, as renderWithIntl renders, so the list stays mounted and renders again.
    view.rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <GroupMembers groupId={5} memberCount={102} />
      </NextIntlClientProvider>,
    );
    expect(screen.getByRole("button", { name: "Show more" })).toHaveFocus();

    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(await screen.findByRole("row", { name: /Person 101 / })).toHaveFocus();
  });
});
