import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, within } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";
import type { RoleAssignmentResponse } from "@/core/permissions/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const listRoleAssignments = vi.hoisted(() => vi.fn());
vi.mock("@/core/permissions/client", () => ({ listRoleAssignments }));

import PeoplePage from "@/app/dashboard/permissions/(tabs)/people/PeoplePage";

const SARA_AS_ADMIN: RoleAssignmentResponse = {
  id: 1,
  assignee_type: "user",
  assignee_id: 17,
  assignee_name: "Sara Ahmed",
  role_id: 2,
  role_name: "admin",
  scope: "global",
  scope_object_id: null,
  source: "user",
  assigned_at: "2026-10-02T09:00:00Z",
};

describe("PeoplePage", () => {
  beforeEach(() => {
    listRoleAssignments.mockReset();
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("lists the role assignments the caller may see", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [SARA_AS_ADMIN], total: 1 });
    renderWithIntl(<PeoplePage />);

    const table = await screen.findByRole("table", { name: "Who has access" });
    expect(within(table).getByRole("row", { name: /Sara Ahmed/ })).toBeInTheDocument();
    expect(listRoleAssignments).toHaveBeenCalledWith("test-token");
  });

  it("shows a spinner while the assignments load", () => {
    listRoleAssignments.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<PeoplePage />);

    expect(screen.getByRole("status", { name: "Loading who has access…" })).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("says so when no role has been given to anyone", async () => {
    listRoleAssignments.mockResolvedValue({ assignments: [], total: 0 });
    renderWithIntl(<PeoplePage />);

    expect(await screen.findByText("No roles have been given to anyone yet.")).toBeInTheDocument();
  });

  it("says so when the assignments cannot be loaded", async () => {
    listRoleAssignments.mockRejectedValue(new Error("boom"));
    renderWithIntl(<PeoplePage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load who has access. Try again later.",
    );
  });
});
