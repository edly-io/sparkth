import type { RoleAssignmentResponse } from "@/core/permissions/types";

/** One assignee with every role assignment listed for them. */
export interface AssigneeRoles {
  id: number;
  name: string;
  username: string;
  assignments: RoleAssignmentResponse[];
}

/** Gathers role assignments by assignee, keeping the order they arrive in. */
export function groupRoleAssignmentsByAssignee(
  assignments: RoleAssignmentResponse[],
): AssigneeRoles[] {
  const assignees = new Map<number, AssigneeRoles>();
  for (const assignment of assignments) {
    const assignee = assignees.get(assignment.assignee_id);
    if (assignee) {
      assignee.assignments.push(assignment);
    } else {
      assignees.set(assignment.assignee_id, {
        id: assignment.assignee_id,
        name: assignment.assignee_name,
        username: assignment.assignee_username,
        assignments: [assignment],
      });
    }
  }
  return [...assignees.values()];
}
