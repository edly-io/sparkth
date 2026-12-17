import { describe, it, expect, vi, beforeEach } from "vitest";

import {
  addGroupMembers,
  listGroupRoles,
  assignRoleToGroups,
  assignRoleToUsers,
  createGroup,
  createRole,
  deleteGroup,
  deleteRole,
  getGroup,
  getRole,
  listGroupMembers,
  listGroups,
  listPermissions,
  listRoleAssignments,
  listRoleGroupAssignments,
  listRoles,
  listRoleUserAssignments,
  removeGroupMember,
  revokeGroupRoleAssignment,
  revokeUserRoleAssignment,
  setRolePermissions,
  updateGroup,
  updateRoleDetails,
} from "@/core/permissions/client";

import { mockFetch, sentRequest } from "@/tests/lib/utils";

vi.mock("@/core/auth/tokens", () => ({
  getStoredToken: vi.fn().mockReturnValue(null),
}));

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("listRoles", () => {
  it("GETs /api/v1/permissions/roles and returns the roles", async () => {
    const roles = [
      { id: 1, name: "admin", description: "Everything", permissions: [], is_builtin: true },
    ];
    const spy = mockFetch(roles);

    const result = await listRoles("test-token");

    const request = sentRequest(spy);
    expect(request.method).toBe("GET");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/roles");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(roles);
  });
});

describe("getRole", () => {
  it("GETs /api/v1/permissions/roles/{id} and returns the role", async () => {
    const role = { id: 7, name: "grader", description: null, permissions: ["role.read"] };
    const spy = mockFetch(role);

    const result = await getRole("test-token", 7);

    const request = sentRequest(spy);
    expect(request.method).toBe("GET");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/roles/7");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(role);
  });
});

describe("listRoleAssignments", () => {
  it("GETs the asked page of /api/v1/permissions/assignments and returns it with its total", async () => {
    const page = { assignments: [], total: 0 };
    const spy = mockFetch(page);

    const result = await listRoleAssignments("test-token", { limit: 51, offset: 50 });

    const request = sentRequest(spy);
    const url = new URL(request.url);
    expect(request.method).toBe("GET");
    expect(url.pathname).toBe("/api/v1/permissions/assignments");
    expect(url.searchParams.get("limit")).toBe("51");
    expect(url.searchParams.get("offset")).toBe("50");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(page);
  });
});

describe("listGroups", () => {
  it("GETs /api/v1/permissions/groups and returns the groups", async () => {
    const groups = [{ id: 3, name: "Editors", description: null }];
    const spy = mockFetch(groups);

    const result = await listGroups("test-token");

    const request = sentRequest(spy);
    expect(request.method).toBe("GET");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/groups");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(groups);
  });
});

describe("createGroup", () => {
  it("POSTs the name and description to /api/v1/permissions/groups and returns the new group", async () => {
    const created = { id: 7, name: "CS staff", description: null, member_count: 0, role_count: 0 };
    const spy = mockFetch(created, 201);

    const result = await createGroup("test-token", { name: "CS staff", description: null });

    const request = sentRequest(spy);
    expect(request.method).toBe("POST");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/groups");
    expect(await request.json()).toEqual({ name: "CS staff", description: null });
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(created);
  });
});

describe("getGroup", () => {
  it("GETs /api/v1/permissions/groups/{id} and returns the group", async () => {
    const group = { id: 7, name: "CS staff", description: null, member_count: 3, role_count: 1 };
    const spy = mockFetch(group);

    const result = await getGroup("test-token", 7);

    const request = sentRequest(spy);
    expect(request.method).toBe("GET");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/groups/7");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(group);
  });
});

describe("createRole", () => {
  it("POSTs the name and description to /api/v1/permissions/roles and returns the new role", async () => {
    const created = { id: 9, name: "Grader", description: "Marks work." };
    const spy = mockFetch(created, 201);

    const result = await createRole("test-token", { name: "Grader", description: "Marks work." });

    const request = sentRequest(spy);
    expect(request.method).toBe("POST");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/roles");
    expect(await request.json()).toEqual({ name: "Grader", description: "Marks work." });
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(created);
  });

  it("sends the permissions the new role starts with", async () => {
    const spy = mockFetch({ id: 9, name: "Grader" }, 201);

    await createRole("test-token", {
      name: "Grader",
      description: null,
      permissions: ["role.read", "group.read"],
    });

    expect(await sentRequest(spy).json()).toEqual({
      name: "Grader",
      description: null,
      permissions: ["role.read", "group.read"],
    });
  });
});

describe("listPermissions", () => {
  it("GETs /api/v1/permissions and returns every permission with what it is for", async () => {
    const permissions = [
      {
        name: "role.update",
        label: "Change roles",
        description: "Choose what a role allows.",
        category: "Users & access",
        risks: ["delegates_access"],
        requires: [],
      },
    ];
    const spy = mockFetch(permissions);

    const result = await listPermissions("test-token");

    const request = sentRequest(spy);
    expect(request.method).toBe("GET");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(permissions);
  });
});

describe("setRolePermissions", () => {
  it("PUTs the full list to /api/v1/permissions/roles/{id}/permissions and returns the role", async () => {
    const saved = { id: 7, name: "grader", permissions: ["role.read", "group.read"] };
    const spy = mockFetch(saved);

    const result = await setRolePermissions("test-token", 7, ["role.read", "group.read"]);

    const request = sentRequest(spy);
    expect(request.method).toBe("PUT");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/roles/7/permissions");
    expect(await request.json()).toEqual({ permissions: ["role.read", "group.read"] });
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(saved);
  });
});

describe("updateRoleDetails", () => {
  it("PATCHes the changed details to /api/v1/permissions/roles/{id} and returns the role", async () => {
    const updated = { id: 7, name: "Reviewer", description: "Reviews work." };
    const spy = mockFetch(updated);

    const result = await updateRoleDetails("test-token", 7, { name: "Reviewer" });

    const request = sentRequest(spy);
    expect(request.method).toBe("PATCH");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/roles/7");
    expect(await request.json()).toEqual({ name: "Reviewer" });
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(updated);
  });
});

describe("deleteRole", () => {
  it("DELETEs /api/v1/permissions/roles/{id}", async () => {
    const spy = mockFetch(null, 204);

    await deleteRole("test-token", 5);

    const request = sentRequest(spy);
    expect(request.method).toBe("DELETE");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/roles/5");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
  });
});

describe("listGroupMembers", () => {
  it("GETs the asked page of the group's members and returns them", async () => {
    const members = [{ user_id: 3, name: "Sara Ahmed", username: "sara", added_at: "2026-10-20" }];
    const spy = mockFetch(members);

    const result = await listGroupMembers("test-token", 7, { limit: 20, offset: 40 });

    const request = sentRequest(spy);
    const url = new URL(request.url);
    expect(request.method).toBe("GET");
    expect(url.pathname).toBe("/api/v1/permissions/groups/7/members");
    expect(url.searchParams.get("limit")).toBe("20");
    expect(url.searchParams.get("offset")).toBe("40");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(members);
  });
});

describe("listGroupRoles", () => {
  it("GETs one page of /api/v1/permissions/groups/{id}/roles and returns it", async () => {
    const roles = [
      {
        id: 1,
        group_id: 7,
        group_name: "Reviewers",
        role_id: 3,
        role_name: "course_editor",
        scope: "global",
        scope_object_id: null,
        assigned_at: "2026-12-17T09:00:00Z",
      },
    ];
    const spy = mockFetch(roles);

    const result = await listGroupRoles("test-token", 7, { limit: 51, offset: 50 });

    const url = new URL(sentRequest(spy).url);
    expect(url.pathname).toBe("/api/v1/permissions/groups/7/roles");
    expect(url.searchParams.get("limit")).toBe("51");
    expect(url.searchParams.get("offset")).toBe("50");
    expect(sentRequest(spy).headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(roles);
  });
});

describe("addGroupMembers", () => {
  it("POSTs the users to /api/v1/permissions/groups/{id}/members and returns their memberships", async () => {
    const added = [
      { user_id: 3, name: "Sara Ahmed", username: "sara", added_at: "2026-12-17T09:00:00Z" },
    ];
    const spy = mockFetch(added, 201);

    const result = await addGroupMembers("test-token", 7, [3, 4]);

    const request = sentRequest(spy);
    expect(request.method).toBe("POST");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/groups/7/members");
    expect(await request.json()).toEqual({ user_ids: [3, 4] });
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(added);
  });
});

describe("removeGroupMember", () => {
  it("DELETEs the user from /api/v1/permissions/groups/{id}/members", async () => {
    const spy = mockFetch(null, 204);

    await removeGroupMember("test-token", 7, 3);

    const request = sentRequest(spy);
    expect(request.method).toBe("DELETE");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/groups/7/members");
    expect(await request.json()).toEqual({ user_ids: [3] });
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
  });
});

describe("updateGroup", () => {
  it("PATCHes the changed details to /api/v1/permissions/groups/{id} and returns the group", async () => {
    const updated = { id: 7, name: "Reviewers", description: null, member_count: 2, role_count: 1 };
    const spy = mockFetch(updated);

    const result = await updateGroup("test-token", 7, { name: "Reviewers" });

    const request = sentRequest(spy);
    expect(request.method).toBe("PATCH");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/groups/7");
    expect(await request.json()).toEqual({ name: "Reviewers" });
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(updated);
  });
});

describe("deleteGroup", () => {
  it("DELETEs /api/v1/permissions/groups/{id}", async () => {
    const spy = mockFetch(null, 204);

    await deleteGroup("test-token", 7);

    const request = sentRequest(spy);
    expect(request.method).toBe("DELETE");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/groups/7");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
  });
});

describe("listRoleUserAssignments", () => {
  it("GETs the asked page of the role's user assignments and returns them", async () => {
    const assignments = [{ id: 4, user_id: 9, name: "Sara Ahmed", username: "sara" }];
    const spy = mockFetch(assignments);

    const result = await listRoleUserAssignments("test-token", 7, { limit: 20, offset: 40 });

    const request = sentRequest(spy);
    const url = new URL(request.url);
    expect(request.method).toBe("GET");
    expect(url.pathname).toBe("/api/v1/permissions/roles/7/assignments/users");
    expect(url.searchParams.get("limit")).toBe("20");
    expect(url.searchParams.get("offset")).toBe("40");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(assignments);
  });
});

describe("listRoleGroupAssignments", () => {
  it("GETs the asked page of the role's group assignments and returns them", async () => {
    const assignments = [{ id: 2, group_id: 3, group_name: "CS staff" }];
    const spy = mockFetch(assignments);

    const result = await listRoleGroupAssignments("test-token", 7, { limit: 20, offset: 0 });

    const request = sentRequest(spy);
    const url = new URL(request.url);
    expect(request.method).toBe("GET");
    expect(url.pathname).toBe("/api/v1/permissions/roles/7/assignments/groups");
    expect(url.searchParams.get("limit")).toBe("20");
    expect(url.searchParams.get("offset")).toBe("0");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(assignments);
  });
});

describe("revokeUserRoleAssignment", () => {
  it("DELETEs the named assignment from the role's user assignments", async () => {
    const spy = mockFetch(null, 204);

    await revokeUserRoleAssignment("test-token", 7, 4);

    const request = sentRequest(spy);
    expect(request.method).toBe("DELETE");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/roles/7/assignments/users");
    expect(await request.json()).toEqual({ assignment_ids: [4] });
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
  });
});

describe("revokeGroupRoleAssignment", () => {
  it("DELETEs the named assignment from the role's group assignments", async () => {
    const spy = mockFetch(null, 204);

    await revokeGroupRoleAssignment("test-token", 7, 2);

    const request = sentRequest(spy);
    expect(request.method).toBe("DELETE");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/roles/7/assignments/groups");
    expect(await request.json()).toEqual({ assignment_ids: [2] });
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
  });
});

describe("assignRoleToUsers", () => {
  it("POSTs the users and the scope with its object to the role's user assignments", async () => {
    const spy = mockFetch([], 201);

    await assignRoleToUsers("test-token", 7, [17, 18], {
      name: "group",
      object: { id: "3", name: "CS staff" },
    });

    const request = sentRequest(spy);
    expect(request.method).toBe("POST");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/roles/7/assignments/users");
    expect(await request.json()).toEqual({
      user_ids: [17, 18],
      scope: "group",
      scope_object_id: "3",
    });
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
  });
});

describe("assignRoleToGroups", () => {
  it("POSTs the groups and a scope without an object to the role's group assignments", async () => {
    const spy = mockFetch([], 201);

    await assignRoleToGroups("test-token", 7, [3], { name: "global", object: null });

    const request = sentRequest(spy);
    expect(request.method).toBe("POST");
    expect(new URL(request.url).pathname).toBe("/api/v1/permissions/roles/7/assignments/groups");
    expect(await request.json()).toEqual({
      group_ids: [3],
      scope: "global",
      scope_object_id: null,
    });
  });
});
