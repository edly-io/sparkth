import { describe, it, expect } from "vitest";
import { groupRoleAssignmentsByAssignee } from "@/core/permissions/assignees";
import type { RoleAssignmentResponse } from "@/core/permissions/types";

const SARA_AS_ADMIN: RoleAssignmentResponse = {
  id: 1,
  assignee_type: "user",
  assignee_id: 17,
  assignee_name: "Sara Ahmed",
  assignee_username: "sara",
  role_id: 2,
  role_name: "admin",
  scope: "global",
  scope_object_id: null,
  source: "user",
  assigned_at: "2026-10-02T09:00:00Z",
};

describe("groupRoleAssignmentsByAssignee", () => {
  it("gathers each assignee's assignments, keeping the order they arrive in", () => {
    const saraAsAuthor = { ...SARA_AS_ADMIN, id: 2, role_id: 5, role_name: "course_author" };
    const omarAsAdmin = {
      ...SARA_AS_ADMIN,
      id: 3,
      assignee_id: 18,
      assignee_name: "Omar Farooq",
      assignee_username: "omar",
    };

    expect(groupRoleAssignmentsByAssignee([SARA_AS_ADMIN, saraAsAuthor, omarAsAdmin])).toEqual([
      { id: 17, name: "Sara Ahmed", username: "sara", assignments: [SARA_AS_ADMIN, saraAsAuthor] },
      { id: 18, name: "Omar Farooq", username: "omar", assignments: [omarAsAdmin] },
    ]);
  });

  it("gives no assignees for no assignments", () => {
    expect(groupRoleAssignmentsByAssignee([])).toEqual([]);
  });
});
