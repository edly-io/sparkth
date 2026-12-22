import { describe, it, expect } from "vitest";
import {
  ASSIGN_ROLE_PATH,
  GROUPS_PATH,
  ROLES_PATH,
  getAssignRolePath,
  getAssignRoleToGroupPath,
  getGroupPath,
  getRolePath,
} from "@/core/permissions/paths";

describe("getRolePath", () => {
  it("is the role page under Roles, naming the role by id", () => {
    expect(getRolePath(7)).toBe(`${ROLES_PATH}/role?id=7`);
    expect(ROLES_PATH).toBe("/dashboard/permissions/roles");
  });
});

describe("getAssignRolePath", () => {
  it("is the Assign role page with the role filled in", () => {
    expect(getAssignRolePath(7)).toBe(`${ASSIGN_ROLE_PATH}?role=7`);
    expect(ASSIGN_ROLE_PATH).toBe("/dashboard/permissions/assign");
  });
});

describe("getAssignRoleToGroupPath", () => {
  it("is the Assign role page with the group filled in", () => {
    expect(getAssignRoleToGroupPath(4)).toBe(`${ASSIGN_ROLE_PATH}?group=4`);
  });
});

describe("getGroupPath", () => {
  it("is the group page under Groups, naming the group by id", () => {
    expect(getGroupPath(4)).toBe(`${GROUPS_PATH}/group?id=4`);
  });

  it("names the tab to open, when given one", () => {
    expect(getGroupPath(4, "roles")).toBe(`${GROUPS_PATH}/group?id=4&tab=roles`);
    expect(GROUPS_PATH).toBe("/dashboard/permissions/groups");
  });
});
