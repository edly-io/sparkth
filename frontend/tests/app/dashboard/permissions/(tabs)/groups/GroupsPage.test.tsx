import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const { listGroups, createGroup } = vi.hoisted(() => ({
  listGroups: vi.fn(),
  createGroup: vi.fn(),
}));
vi.mock("@/core/permissions/client", () => ({ listGroups, createGroup }));
const checkPermissions = vi.hoisted(() => vi.fn());
vi.mock("@/lib/permissions/client", () => ({ checkPermissions }));
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

import GroupsPage from "@/app/dashboard/permissions/(tabs)/groups/GroupsPage";

beforeEach(() => {
  vi.clearAllMocks();
  checkPermissions.mockResolvedValue([true]);
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("GroupsPage", () => {
  it("lists the groups the caller may read, with their counts", async () => {
    listGroups.mockResolvedValue([
      { id: 3, name: "Editors", description: null, member_count: 4, role_count: 1 },
    ]);
    renderWithIntl(<GroupsPage />);

    const list = await screen.findByRole("list", { name: "Groups" });
    expect(within(list).getByRole("listitem")).toHaveTextContent("Editors");
    expect(within(list).getByRole("listitem")).toHaveTextContent("4 members · 1 role");
    expect(listGroups).toHaveBeenCalledWith("test-token");
  });

  it("says so when there are no groups", async () => {
    listGroups.mockResolvedValue([]);
    renderWithIntl(<GroupsPage />);

    expect(await screen.findByText("No groups yet.")).toBeInTheDocument();
  });

  it("says so when loading the groups fails", async () => {
    listGroups.mockRejectedValue(new Error("boom"));
    renderWithIntl(<GroupsPage />);

    expect(
      await screen.findByText("Couldn't load the groups. Try again later."),
    ).toBeInTheDocument();
  });

  it("says what a group is for above the list", async () => {
    listGroups.mockResolvedValue([
      { id: 3, name: "Editors", description: null, member_count: 4, role_count: 1 },
    ]);
    renderWithIntl(<GroupsPage />);

    expect(
      await screen.findByText(
        "Everyone in a group gets the roles the group has. Open a group to manage its members and roles.",
      ),
    ).toBeInTheDocument();
  });

  it("takes the dialog away when it is cancelled", async () => {
    listGroups.mockResolvedValue([]);
    renderWithIntl(<GroupsPage />);

    await userEvent.click(await screen.findByRole("button", { name: "Create group" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(createGroup).not.toHaveBeenCalled();
  });

  it("stays on the tab, with the dialog open, when creating fails", async () => {
    listGroups.mockResolvedValue([]);
    createGroup.mockRejectedValue(new Error("boom"));
    renderWithIntl(<GroupsPage />);

    await userEvent.click(await screen.findByRole("button", { name: "Create group" }));
    await userEvent.type(screen.getByLabelText("Name"), "Reviewers");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't create the group. Try again.",
    );
    expect(push).not.toHaveBeenCalled();
  });

  it("creates a group, opens its page and takes the dialog away", async () => {
    listGroups.mockResolvedValue([]);
    createGroup.mockResolvedValue({
      id: 8,
      name: "Reviewers",
      description: null,
      member_count: 0,
      role_count: 0,
    });
    renderWithIntl(<GroupsPage />);

    await userEvent.click(await screen.findByRole("button", { name: "Create group" }));
    await userEvent.type(screen.getByLabelText("Name"), "Reviewers");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(createGroup).toHaveBeenCalledWith("test-token", {
      name: "Reviewers",
      description: null,
    });
    expect(push).toHaveBeenCalledWith("/dashboard/permissions/groups/group?id=8");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("offers Create group to someone who may create groups, even with no groups yet", async () => {
    listGroups.mockResolvedValue([]);
    renderWithIntl(<GroupsPage />);

    expect(await screen.findByRole("button", { name: "Create group" })).toBeInTheDocument();
    expect(checkPermissions).toHaveBeenCalledWith("test-token", [
      { permission: "group.create", scope: "global" },
    ]);
  });

  it("offers no Create group to someone who may not create groups", async () => {
    checkPermissions.mockResolvedValue([false]);
    listGroups.mockResolvedValue([]);
    renderWithIntl(<GroupsPage />);

    await screen.findByText("No groups yet.");
    expect(screen.queryByRole("button", { name: "Create group" })).not.toBeInTheDocument();
  });
});
