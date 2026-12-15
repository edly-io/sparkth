import { describe, it, expect, vi } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { NameAndDescriptionFields } from "@/core/permissions/components/ui/NameAndDescriptionFields";

function renderFields(nameError?: string) {
  const onNameChange = vi.fn();
  const onDescriptionChange = vi.fn();
  renderWithIntl(
    <NameAndDescriptionFields
      name=""
      description=""
      nameError={nameError}
      descriptionRows={2}
      onNameChange={onNameChange}
      onDescriptionChange={onDescriptionChange}
    />,
  );
  return { onNameChange, onDescriptionChange };
}

describe("NameAndDescriptionFields", () => {
  it("labels the name and description, each as long as a role or group allows", () => {
    renderFields();

    expect(screen.getByLabelText("Name")).toHaveAttribute("maxLength", "50");
    expect(screen.getByLabelText("Description")).toHaveAttribute("maxLength", "255");
  });

  it("passes on what is typed into each field", async () => {
    const user = userEvent.setup();
    const { onNameChange, onDescriptionChange } = renderFields();

    await user.type(screen.getByLabelText("Name"), "S");
    await user.type(screen.getByLabelText("Description"), "D");

    expect(onNameChange).toHaveBeenCalledWith("S");
    expect(onDescriptionChange).toHaveBeenCalledWith("D");
  });

  it("shows the name's error under it", () => {
    renderFields("That name is taken.");

    const name = screen.getByLabelText("Name");
    expect(name).toBeInvalid();
    expect(name).toHaveAccessibleDescription("That name is taken.");
  });
});
