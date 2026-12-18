import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { ApiRequestError } from "@/lib/api";
import type { UserSummary } from "@/core/users/client";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const listUsers = vi.hoisted(() => vi.fn());
vi.mock("@/core/users/client", () => ({ listUsers }));

import { AddMembersDialog } from "@/core/permissions/components/ui/AddMembersDialog";

const SARA: UserSummary = {
  id: 17,
  name: "Sara Ahmed",
  username: "sara",
  email: "sara@example.com",
};
const OMAR: UserSummary = {
  id: 18,
  name: "Omar Farooq",
  username: "omar",
  email: "omar@example.com",
};

/** Searches for `text` and picks the user named `name` from the matches. */
async function pick(text: string, name: string) {
  const dialog = screen.getByRole("dialog");
  const box = within(dialog).getByRole("combobox", { name: "Find users" });
  await userEvent.clear(box);
  await userEvent.type(box, text);
  await userEvent.click(await within(dialog).findByRole("option", { name: new RegExp(name) }));
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
  listUsers.mockImplementation(async (_token: string, query: { identifier?: string }) =>
    [SARA, OMAR].filter((user) => user.username.startsWith(query.identifier ?? "")),
  );
});

describe("AddMembersDialog", () => {
  it("adds every user picked to the group", async () => {
    const onAdd = vi.fn().mockResolvedValue(undefined);
    renderWithIntl(<AddMembersDialog groupName="Reviewers" onAdd={onAdd} onClose={() => {}} />);

    expect(screen.getByRole("dialog", { name: "Add members to Reviewers" })).toHaveTextContent(
      "They get every role this group has.",
    );
    await pick("sa", "Sara Ahmed");
    await pick("om", "Omar Farooq");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(onAdd).toHaveBeenCalledWith([17, 18]);
  });

  it("adds no one when Enter is pressed in the search box", async () => {
    const onAdd = vi.fn().mockResolvedValue(undefined);
    renderWithIntl(<AddMembersDialog groupName="Reviewers" onAdd={onAdd} onClose={() => {}} />);

    await pick("sa", "Sara Ahmed");
    await userEvent.type(screen.getByRole("combobox", { name: "Find users" }), "om{Enter}");

    expect(onAdd).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog", { name: "Add members to Reviewers" })).toBeInTheDocument();
  });

  it("stays busy and can't be closed while adding, and once added", async () => {
    let finishAdding = () => {};
    const onAdd = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          finishAdding = resolve;
        }),
    );
    const onClose = vi.fn();
    renderWithIntl(<AddMembersDialog groupName="Reviewers" onAdd={onAdd} onClose={onClose} />);

    await pick("sa", "Sara Ahmed");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(screen.getByRole("button", { name: "Adding..." })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    expect(onClose).not.toHaveBeenCalled();

    finishAdding();
    await vi.waitFor(() => expect(onAdd).toHaveBeenCalledOnce());
    expect(screen.getByRole("button", { name: "Adding..." })).toBeDisabled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("offers Add only once a user is picked", async () => {
    renderWithIntl(<AddMembersDialog groupName="Reviewers" onAdd={vi.fn()} onClose={() => {}} />);

    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();
    await pick("sa", "Sara Ahmed");
    expect(screen.getByRole("button", { name: "Add" })).toBeEnabled();
  });

  it("stays open and says so when adding fails", async () => {
    const onClose = vi.fn();
    const onAdd = vi.fn().mockRejectedValue(new Error("network down"));
    renderWithIntl(<AddMembersDialog groupName="Reviewers" onAdd={onAdd} onClose={onClose} />);

    await pick("sa", "Sara Ahmed");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't add the members. Try again.",
    );
    expect(screen.getByRole("button", { name: "Add" })).toBeEnabled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it.each([
    [403, "You can't add members to this group."],
    [404, "The group or a user you picked no longer exists."],
  ])("says why, with no Try again, when adding is refused with %i", async (status, message) => {
    const onAdd = vi
      .fn()
      .mockRejectedValue(new ApiRequestError({ message: "", fieldErrors: {} }, status));
    renderWithIntl(<AddMembersDialog groupName="Reviewers" onAdd={onAdd} onClose={() => {}} />);

    await pick("sa", "Sara Ahmed");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(message);
  });

  it("says when no user matches the search", async () => {
    renderWithIntl(<AddMembersDialog groupName="Reviewers" onAdd={vi.fn()} onClose={() => {}} />);

    await userEvent.type(screen.getByRole("combobox", { name: "Find users" }), "zz");

    expect(
      await screen.findByText(
        "No user matches “zz”. Users need a Sparkth account before they can join a group.",
      ),
    ).toBeInTheDocument();
  });

  it("closes the list of matches on Escape, keeping the dialog and the users picked", async () => {
    const onClose = vi.fn();
    renderWithIntl(<AddMembersDialog groupName="Reviewers" onAdd={vi.fn()} onClose={onClose} />);

    await pick("sa", "Sara Ahmed");
    await userEvent.type(screen.getByRole("combobox", { name: "Find users" }), "r");
    expect(await screen.findByRole("listbox")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");

    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("list", { name: "Selected users" })).toHaveTextContent("Sara Ahmed");
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });

  it("closes on Cancel without adding anyone", async () => {
    const onAdd = vi.fn();
    const onClose = vi.fn();
    renderWithIntl(<AddMembersDialog groupName="Reviewers" onAdd={onAdd} onClose={onClose} />);

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onClose).toHaveBeenCalled();
    expect(onAdd).not.toHaveBeenCalled();
  });
});
