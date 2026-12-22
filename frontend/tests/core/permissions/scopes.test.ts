import { afterEach, describe, it, expect, vi } from "vitest";
import {
  getObjectsByScope,
  getPluginScope,
  getRoleScopes,
  getStoredScope,
  isObjectlessScope,
  isScopeSelected,
} from "@/core/permissions/scopes";
import type { GroupResponse, PermissionResponse, RoleResponse } from "@/core/permissions/types";
import type { PluginState } from "@/core/plugins/types";
import { PLUGIN_PERMISSION_SCOPES, type PluginPermissionScope } from "@/lib/permissions/slots";

const CONVERSATION: PluginPermissionScope = {
  name: "conversation",
  useObjectLabel: () => "Which conversation",
  parent: "user",
  listObjects: vi.fn(),
};

afterEach(() => {
  PLUGIN_PERMISSION_SCOPES.clear();
});

describe("getStoredScope", () => {
  it("is the scope kind alone when the scope names no object", () => {
    expect(getStoredScope("global", null)).toBe("global");
  });

  it("joins the scope kind and its object with a colon", () => {
    expect(getStoredScope("plugin", "openedx")).toBe("plugin:openedx");
  });
});

describe("isScopeSelected", () => {
  it("is selected for a scope that names no object", () => {
    expect(isScopeSelected({ name: "global", object: null })).toBe(true);
    expect(isScopeSelected({ name: "whitelist", object: null })).toBe(true);
  });

  it("needs the object for a scope that names one", () => {
    expect(isScopeSelected({ name: "group", object: null })).toBe(false);
    expect(isScopeSelected({ name: "group", object: { id: "3", name: "CS staff" } })).toBe(true);
  });

  it("is not selected before a scope is chosen", () => {
    expect(isScopeSelected(null)).toBe(false);
  });
});

describe("isObjectlessScope", () => {
  it.each(["global", "whitelist"])("is true for %s, which names no object", (scope) => {
    expect(isObjectlessScope(scope)).toBe(true);
  });

  it.each(["group", "plugin", "conversation", "course"])(
    "is false for %s, which names an object or is not a core scope",
    (scope) => {
      expect(isObjectlessScope(scope)).toBe(false);
    },
  );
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
  function permission(name: string, scopes: string[]): PermissionResponse {
    return { name, label: name, description: "", category: "", risks: [], requires: [], scopes };
  }
  const SEE_GROUPS = permission("group.read", ["global", "group"]);
  const SEE_ROLE = permission("role.read", ["global", "role"]);
  const EDIT_GROUPS = permission("group.update", ["global", "group"]);

  it("gives every scope one of the role's permissions can be granted at, in the order core declares them", () => {
    const permissions = [SEE_GROUPS, SEE_ROLE, EDIT_GROUPS];

    expect(getRoleScopes(role(["group.read", "group.update"]), permissions)).toEqual([
      "global",
      "group",
    ]);
    expect(getRoleScopes(role(["role.read", "group.read"]), permissions)).toEqual([
      "global",
      "group",
      "role",
    ]);
  });

  it("gives no scope for a role that holds no permissions", () => {
    expect(getRoleScopes(role([]), [SEE_ROLE, SEE_GROUPS])).toEqual([]);
  });

  it("gives a plugin's scope only once the plugin registered it, after core's scopes", () => {
    const readChats = permission("compose.conversation.read", ["conversation", "user", "global"]);

    expect(getRoleScopes(role([readChats.name]), [readChats])).toEqual(["global", "user"]);

    PLUGIN_PERMISSION_SCOPES.set("compose", [CONVERSATION]);
    expect(getRoleScopes(role([readChats.name]), [readChats])).toEqual([
      "global",
      "user",
      "conversation",
    ]);
  });
});

describe("getPluginScope", () => {
  it("is the scope a plugin registered under that name", () => {
    PLUGIN_PERMISSION_SCOPES.set("compose", [CONVERSATION]);

    expect(getPluginScope("conversation")).toBe(CONVERSATION);
  });

  it("is null for a core scope, and for a plugin scope no plugin registered", () => {
    expect(getPluginScope("group")).toBeNull();
    expect(getPluginScope("conversation")).toBeNull();
  });
});

describe("getObjectsByScope", () => {
  it("names each group and role a scope can name, a role by its readable name", () => {
    const group: GroupResponse = {
      id: 3,
      name: "CS staff",
      description: null,
      member_count: 0,
      role_count: 0,
    };
    const role: RoleResponse = {
      id: 5,
      name: "course_author",
      description: null,
      permissions: [],
      is_builtin: false,
      is_default: false,
      user_count: 0,
      group_count: 0,
      risks: [],
    };

    expect(getObjectsByScope([group], [role], [])).toEqual({
      group: [{ id: "3", name: "CS staff" }],
      role: [{ id: "5", name: "Course author" }],
      plugin: [],
    });
  });

  it("names each plugin by its display name", () => {
    const openedx: PluginState = {
      plugin_name: "openedx",
      enabled: true,
      system_enabled: true,
      config: {},
      config_schema: {},
      is_core: true,
      display: { display_name: "Open edX", description: "", icon: null },
      sidebar: null,
      has_frontend: true,
      masked_secrets: {},
      secrets_set: [],
    };

    expect(getObjectsByScope([], [], [openedx]).plugin).toEqual([
      { id: "openedx", name: "Open edX" },
    ]);
  });

  it("names no plugins when they could not be loaded", () => {
    expect(getObjectsByScope([], [], null)).not.toHaveProperty("plugin");
  });
});
