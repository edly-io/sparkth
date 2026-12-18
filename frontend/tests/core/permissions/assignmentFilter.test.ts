import { afterEach, describe, it, expect, vi } from "vitest";
import { getAssignmentFilters, getRoleFilterValue } from "@/core/permissions/assignmentFilter";
import { MAX_SEARCH_QUERY_LENGTH } from "@/core/permissions/constants";
import { PLUGIN_PERMISSION_SCOPES } from "@/lib/permissions/slots";

const ROLES = [
  { id: 1, name: "admin" },
  { id: 2, name: "course_author" },
  { id: 3, name: "Course Author" },
];

describe("getRoleFilterValue", () => {
  it.each([
    ["admin", "admin"],
    ["Course Author", "course_author"],
    ["Lead, maths", "lead_maths"],
  ])("writes %s as %s", (name, value) => {
    expect(getRoleFilterValue(name)).toBe(value);
  });
});

describe("getAssignmentFilters", () => {
  afterEach(() => {
    PLUGIN_PERMISSION_SCOPES.clear();
  });

  it("asks for nothing when the query is empty", () => {
    expect(getAssignmentFilters("", ROLES)).toEqual({
      search: "",
      roleIds: [],
      scopes: [],
      hasNoMatches: false,
    });
  });

  it("searches for the free words, without the filters between them", () => {
    expect(getAssignmentFilters("  Sara role:admin  Ahmed ", ROLES).search).toBe("sara ahmed");
  });

  it("cuts the search to the longest the API accepts", () => {
    const { search } = getAssignmentFilters("a".repeat(MAX_SEARCH_QUERY_LENGTH + 5), ROLES);

    expect(search).toHaveLength(MAX_SEARCH_QUERY_LENGTH);
  });

  it("asks for every role whose name is written the way the filter says", () => {
    expect(getAssignmentFilters("role:admin,course_author", ROLES).roleIds).toEqual([1, 2, 3]);
  });

  it("asks for the kinds of place the filter names", () => {
    expect(getAssignmentFilters("where:plugin where:GROUP", ROLES).scopes).toEqual([
      "group",
      "plugin",
    ]);
  });

  it("asks for a plugin's scope only once the plugin registered it", () => {
    expect(getAssignmentFilters("where:conversation", ROLES)).toMatchObject({
      scopes: [],
      hasNoMatches: true,
    });

    PLUGIN_PERMISSION_SCOPES.set("compose", [
      {
        name: "conversation",
        useObjectLabel: () => "Which conversation",
        parent: "user",
        listObjects: vi.fn(),
      },
    ]);
    expect(getAssignmentFilters("where:conversation", ROLES).scopes).toEqual(["conversation"]);
  });

  it("leaves out a value it does not know while it knows another", () => {
    const filters = getAssignmentFilters("role:admin,nope where:plugin,nowhere", ROLES);

    expect(filters).toMatchObject({ roleIds: [1], scopes: ["plugin"], hasNoMatches: false });
  });

  it.each(["role:nope", "where:nowhere", "role:admin where:nowhere"])(
    "matches nobody when %s names nothing it knows",
    (query) => {
      expect(getAssignmentFilters(query, ROLES).hasNoMatches).toBe(true);
    },
  );

  it("ignores a filter with no value yet", () => {
    expect(getAssignmentFilters("role: where:", ROLES)).toMatchObject({
      roleIds: [],
      scopes: [],
      hasNoMatches: false,
    });
  });
});
