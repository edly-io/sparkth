import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { ApiRequestError } from "@/lib/api";
import { CreateGroupDialog } from "@/core/permissions/components/ui/CreateGroupDialog";

function renderDialog(onCreate = vi.fn().mockResolvedValue(undefined), onClose = vi.fn()) {
  renderWithIntl(<CreateGroupDialog onCreate={onCreate} onClose={onClose} />);
  return { onCreate, onClose };
}

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("CreateGroupDialog", () => {
  it("can't create a group until it has a name", async () => {
    renderDialog();
    const create = screen.getByRole("button", { name: "Create" });

    expect(create).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Name"), "   ");
    expect(create).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Name"), "CS staff");
    expect(create).toBeEnabled();
  });

  it("creates the group with its name and description trimmed, and stays busy for the caller to close", async () => {
    const { onCreate, onClose } = renderDialog();

    await userEvent.type(screen.getByLabelText("Name"), "  CS staff ");
    await userEvent.type(screen.getByLabelText("Description"), " Computer science instructors. ");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(onCreate).toHaveBeenCalledWith({
      name: "CS staff",
      description: "Computer science instructors.",
    });
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
  });

  it("creates a group with no description when it's left empty", async () => {
    const { onCreate } = renderDialog();

    await userEvent.type(screen.getByLabelText("Name"), "CS staff");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(onCreate).toHaveBeenCalledWith({ name: "CS staff", description: null });
  });

  it("says so under the name when another group has it, and stays open", async () => {
    const onCreate = vi
      .fn()
      .mockRejectedValue(
        new ApiRequestError({ message: "Group already exists: CS staff", fieldErrors: {} }, 409),
      );
    const { onClose } = renderDialog(onCreate);

    await userEvent.type(screen.getByLabelText("Name"), "CS staff");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(await screen.findByText("A group with this name already exists.")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("says so when creating fails for another reason, and stays open", async () => {
    const { onClose } = renderDialog(vi.fn().mockRejectedValue(new Error("boom")));

    await userEvent.type(screen.getByLabelText("Name"), "CS staff");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't create the group. Try again.",
    );
    expect(onClose).not.toHaveBeenCalled();
  });

  it("closes without creating anything when cancelled", async () => {
    const { onCreate, onClose } = renderDialog();

    await userEvent.type(screen.getByLabelText("Name"), "CS staff");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onClose).toHaveBeenCalled();
    expect(onCreate).not.toHaveBeenCalled();
  });

  it("can't be closed while the group is being created", async () => {
    const { onClose } = renderDialog(vi.fn(() => new Promise<void>(() => {})));

    await userEvent.type(screen.getByLabelText("Name"), "CS staff");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: "Close" }));

    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("closes on Escape when nothing is being created", async () => {
    const { onClose } = renderDialog();

    await userEvent.keyboard("{Escape}");

    expect(onClose).toHaveBeenCalled();
  });
});
