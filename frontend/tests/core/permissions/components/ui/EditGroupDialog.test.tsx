import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { ApiRequestError } from "@/lib/api";
import { EditGroupDialog } from "@/core/permissions/components/ui/EditGroupDialog";

const GROUP = { name: "CS staff", description: "Computer science instructors." };

function renderDialog(
  onSave = vi.fn().mockResolvedValue(undefined),
  onClose = vi.fn(),
  group = GROUP,
) {
  renderWithIntl(<EditGroupDialog group={group} onSave={onSave} onClose={onClose} />);
  return { onSave, onClose };
}

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("EditGroupDialog", () => {
  it("starts from the group's name and description", () => {
    renderDialog();

    expect(screen.getByLabelText("Name")).toHaveValue("CS staff");
    expect(screen.getByLabelText("Description")).toHaveValue("Computer science instructors.");
  });

  it("can't save until something changes, nor with no name", async () => {
    renderDialog();
    const save = screen.getByRole("button", { name: "Save" });

    expect(save).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("Name"));
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Name"), "Maths staff");
    expect(save).toBeEnabled();
  });

  it("counts a name stored with spaces around it as unchanged", () => {
    renderDialog(undefined, undefined, { name: " CS staff ", description: " Instructors. " });

    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("names no description for the dialog, having none", () => {
    renderDialog();

    expect(screen.getByRole("dialog")).not.toHaveAttribute("aria-describedby");
  });

  it("saves only what changed, trimmed, and stays busy for the caller to close", async () => {
    const { onSave, onClose } = renderDialog();

    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "  Maths staff ");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave).toHaveBeenCalledWith({ name: "Maths staff" });
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
  });

  it("saves an emptied description as empty", async () => {
    const { onSave } = renderDialog();

    await userEvent.clear(screen.getByLabelText("Description"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave).toHaveBeenCalledWith({ description: "" });
  });

  it("says so under the name when another group has it, and stays open", async () => {
    const onSave = vi
      .fn()
      .mockRejectedValue(new ApiRequestError({ message: "taken", fieldErrors: {} }, 409));
    const { onClose } = renderDialog(onSave);

    await userEvent.type(screen.getByLabelText("Name"), " 2");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("A group with this name already exists.")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("says so when saving fails for another reason, and stays open", async () => {
    const { onClose } = renderDialog(vi.fn().mockRejectedValue(new Error("boom")));

    await userEvent.type(screen.getByLabelText("Name"), " 2");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't save the group. Try again.",
    );
    expect(onClose).not.toHaveBeenCalled();
  });

  it("can't be closed while saving", async () => {
    const { onClose } = renderDialog(vi.fn(() => new Promise<void>(() => {})));

    await userEvent.type(screen.getByLabelText("Name"), " 2");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: "Close" }));

    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("closes without saving when cancelled", async () => {
    const { onSave, onClose } = renderDialog();

    await userEvent.type(screen.getByLabelText("Name"), " 2");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onClose).toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();
  });
});
