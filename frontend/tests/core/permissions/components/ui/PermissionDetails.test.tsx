import { describe, it, expect, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { PermissionDetails } from "@/core/permissions/components/ui/PermissionDetails";
import type { PermissionResponse, RoleResponse } from "@/core/permissions/types";

const PERMISSION: PermissionResponse = {
  name: "role.update",
  label: "Edit roles",
  description: "Choose what a role allows.",
  category: "Users & access",
  risks: ["delegates_access", "deletes"],
  requires: [],
  scopes: ["global"],
};

const ADMIN: RoleResponse = {
  id: 1,
  name: "admin",
  description: null,
  permissions: ["role.update"],
  is_builtin: true,
  is_default: false,
  user_count: 0,
  group_count: 0,
  risks: [],
};

function renderDetails(grantedRoles: RoleResponse[] = [ADMIN], onClose = vi.fn()) {
  renderWithIntl(
    <PermissionDetails permission={PERMISSION} grantedRoles={grantedRoles} onClose={onClose} />,
  );
  return { onClose };
}

describe("PermissionDetails", () => {
  it("names the permission with its category, internal name and description", () => {
    renderDetails();

    const details = screen.getByRole("dialog", { name: "Edit roles" });
    expect(within(details).getByText("Users & access")).toBeInTheDocument();
    expect(within(details).getByRole("heading", { name: "Edit roles" })).toBeInTheDocument();
    expect(within(details).getByText("role.update")).toBeInTheDocument();
    expect(within(details).getByText("Choose what a role allows.")).toBeInTheDocument();
  });

  it("explains each of its risks", () => {
    renderDetails();

    const notes = screen.getAllByRole("note");
    expect(notes).toHaveLength(2);
    expect(within(notes[0]).getByText("Can give others access")).toBeInTheDocument();
    expect(notes[0]).toHaveTextContent("Anyone with this permission can give themselves or others");
    expect(within(notes[1]).getByText("Can delete")).toBeInTheDocument();
    expect(notes[1]).toHaveTextContent("Anyone with this permission can permanently remove data.");
  });

  it("links to each role that has it", () => {
    renderDetails();

    expect(screen.getByRole("link", { name: "Admin" })).toHaveAttribute(
      "href",
      "/dashboard/permissions/roles/role?id=1",
    );
  });

  it("says when no role has it", () => {
    renderDetails([]);

    expect(
      screen.getByText("None yet. Nobody can do this until a role includes it."),
    ).toBeInTheDocument();
  });

  it("takes focus when it opens, and closes on its button", async () => {
    const { onClose } = renderDetails();

    const close = screen.getByRole("button", { name: "Close details" });
    expect(close).toHaveFocus();
    await userEvent.click(close);

    expect(onClose).toHaveBeenCalled();
  });

  it("closes on Escape", async () => {
    const { onClose } = renderDetails();

    await userEvent.keyboard("{Escape}");

    expect(onClose).toHaveBeenCalled();
  });
});
