import { describe, it, expect } from "vitest";
import {
  filterPermissions,
  getRoleScopes,
  groupByCategory,
} from "@/core/permissions/permissionList";
import type { PermissionResponse, RoleResponse } from "@/core/permissions/types";

function permission(name: string, label: string, category: string): PermissionResponse {
  return { name, label, description: "", category, risks: [], requires: [], scopes: ["global"] };
}

const SEE_ROLES = permission("role.read", "See roles", "Users & access");
const READ_CHATS = permission("compose.conversation.read", "Read conversations", "Compose");
const EDIT_ROLES = permission("role.update", "Edit roles", "Users & access");
const PERMISSIONS = [SEE_ROLES, READ_CHATS, EDIT_ROLES];

describe("groupByCategory", () => {
  it("groups permissions under their category, both in the order first met", () => {
    expect([...groupByCategory(PERMISSIONS)]).toEqual([
      ["Users & access", [SEE_ROLES, EDIT_ROLES]],
      ["Compose", [READ_CHATS]],
    ]);
  });
});

describe("filterPermissions", () => {
  it.each([
    ["label", "edit", [EDIT_ROLES]],
    ["category", "compose", [READ_CHATS]],
    ["internal name", "role.", [SEE_ROLES, EDIT_ROLES]],
    ["nothing typed", "  ", PERMISSIONS],
    ["no match", "nothing like this", []],
  ])("keeps the permissions matching by %s, whatever the case", (_, search, matching) => {
    expect(filterPermissions(PERMISSIONS, search.toUpperCase())).toEqual(matching);
  });
});

describe("getRoleScopes", () => {
  function role(permissions: string[]): RoleResponse {
    return {
      id: 5,
      name: "grader",
      description: null,
      permissions,
      is_builtin: false,
      is_default: false,
      user_count: 0,
      group_count: 0,
      risks: [],
    };
  }
  const SEE_GROUPS = { ...SEE_ROLES, name: "group.read", scopes: ["global", "group"] };
  const SEE_ROLE = { ...SEE_ROLES, name: "role.read", scopes: ["global", "role"] };
  const EDIT_GROUPS = { ...SEE_ROLES, name: "group.update", scopes: ["global", "group"] };

  it("gives the scopes every permission of the role can be granted at", () => {
    const permissions = [SEE_GROUPS, SEE_ROLE, EDIT_GROUPS];

    expect(getRoleScopes(role(["group.read", "group.update"]), permissions)).toEqual([
      "global",
      "group",
    ]);
    expect(getRoleScopes(role(["group.read", "role.read"]), permissions)).toEqual(["global"]);
  });

  it("gives every scope for a role that holds no permission", () => {
    expect(getRoleScopes(role([]), [SEE_GROUPS])).toEqual([
      "global",
      "plugin",
      "group",
      "user",
      "role",
      "whitelist",
    ]);
  });
});
