import { test, expect, type Page } from "@playwright/test";
import type { RoleResponse } from "@/core/permissions/types";
import {
  stubGroups,
  stubPermissionList,
  stubPermissions,
  stubRole,
  stubAssignmentsOfRole,
  stubRoleAssignments,
  stubRoles,
} from "./utils/permissions";

/**
 * The Access & permissions section. Its sidebar entry and its pages need permission.read,
 * role.read and group.read together; the checks and the role and group lists are stubbed
 * (utils/permissions.ts).
 */
const SECTION_PERMISSIONS = ["permission.read", "role.read", "group.read"];

const COURSE_EDITOR: RoleResponse = {
  id: 1,
  name: "Course editor",
  description: "Edits courses",
  permissions: ["role.read"],
  is_builtin: false,
  is_default: false,
  user_count: 0,
  group_count: 0,
  risks: [],
};

/** Opens the dashboard and waits for the sidebar's permission check to be answered. */
async function openDashboard(page: Page): Promise<void> {
  const answered = page.waitForResponse("**/api/v1/permissions/can/batch");
  await page.goto("/dashboard");
  await answered;
}

test.describe("access & permissions", () => {
  test.beforeEach(async ({ page }) => {
    await stubRoles(page, [{ ...COURSE_EDITOR, permissions: [], risks: ["delegates_access"] }]);
    await stubGroups(page, [
      { id: 2, name: "Science faculty", description: null, member_count: 0, role_count: 0 },
    ]);
    await stubRoleAssignments(page, [
      {
        id: 1,
        assignee_id: 17,
        assignee_name: "Sara Ahmed",
        assignee_username: "sara",
        role_id: COURSE_EDITOR.id,
        role_name: COURSE_EDITOR.name,
        scope: "global",
        scope_object_id: null,
        source: "user",
        assigned_at: "2026-10-02T09:00:00Z",
      },
    ]);
  });

  test("opens on People & access from the sidebar and switches to Roles and Groups", async ({
    page,
  }) => {
    await stubPermissions(page, SECTION_PERMISSIONS);
    await openDashboard(page);

    await page.getByRole("link", { name: "Access & permissions" }).first().click();
    await expect(page).toHaveURL(/\/dashboard\/permissions\/people\/?$/);
    await expect(page.getByRole("heading", { name: "Access & permissions" })).toBeVisible();
    await expect(page.getByRole("link", { name: "People & access", exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );
    const people = page.getByRole("table", { name: "Who has access" });
    await expect(people.getByRole("row", { name: /Sara Ahmed/ })).toContainText("Course editor");
    await expect(page.getByText("Showing 1 of 1")).toBeVisible();
    await page.getByRole("button", { name: "Show the roles of Sara Ahmed" }).click();
    const role = people.getByRole("row", { name: /Whole platform/ });
    await expect(role.getByRole("link", { name: "Course editor" })).toBeVisible();
    await expect(role).toContainText("Granted by a user");

    await page.getByRole("link", { name: "Roles", exact: true }).click();
    await expect(page).toHaveURL(/\/dashboard\/permissions\/roles\/?$/);
    await expect(page.getByRole("link", { name: "Roles", exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(page.getByText("Course editor")).toBeVisible();

    await page.getByRole("link", { name: "Groups", exact: true }).click();
    await expect(page).toHaveURL(/\/dashboard\/permissions\/groups\/?$/);
    await expect(page.getByRole("link", { name: "Groups", exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(page.getByText("Science faculty")).toBeVisible();
  });

  test("searches People & access by name", async ({ page }) => {
    await stubPermissions(page, SECTION_PERMISSIONS);
    await page.goto("/dashboard/permissions/people");
    await expect(page.getByRole("table", { name: "Who has access" })).toBeVisible();

    const searched = page.waitForRequest(
      (request) => new URL(request.url()).searchParams.get("search") === "Sara",
    );
    await page.getByRole("searchbox", { name: "Search people" }).fill("Sara");

    await searched;
  });

  test("revokes a role from a person on People & access", async ({ page }) => {
    await stubPermissions(page, [...SECTION_PERMISSIONS, "role.revoke"]);
    let revoked: unknown;
    await page.route("**/api/v1/permissions/roles/1/assignments/users", async (route) => {
      if (route.request().method() !== "DELETE") return route.fallback();
      revoked = route.request().postDataJSON();
      // The list loads again after a revoke, and the role is no longer in it.
      await stubRoleAssignments(page, []);
      return route.fulfill({ status: 204 });
    });
    await page.goto("/dashboard/permissions/people");

    await page.getByRole("button", { name: "Show the roles of Sara Ahmed" }).click();
    await page.getByRole("button", { name: "Revoke Course editor from Sara Ahmed" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Revoke" }).click();

    await expect(page.getByText("No roles have been given to anyone yet.")).toBeVisible();
    expect(revoked).toEqual({ assignment_ids: [1] });
  });

  test("creates a role with the permissions checked", async ({ page }) => {
    await stubPermissions(page, [...SECTION_PERMISSIONS, "role.create", "role.update"]);
    await stubPermissionList(page, [
      {
        name: "role.read",
        label: "See roles",
        description: "See every role and what it allows.",
        category: "Users & access",
        risks: [],
        requires: [],
        scopes: ["global"],
      },
      {
        name: "role.update",
        label: "Change roles",
        description: "Choose what a role allows.",
        category: "Users & access",
        risks: ["delegates_access"],
        requires: [],
        scopes: ["global"],
      },
    ]);
    const sent: unknown[] = [];
    await page.route("**/api/v1/permissions/roles", (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      sent.push(route.request().postDataJSON());
      return route.fulfill({ status: 201, json: {} });
    });
    await page.goto("/dashboard/permissions/roles");

    await page.getByRole("button", { name: "Create role" }).click();
    await page.getByLabel("Name").fill("Grader");
    await page.getByRole("radio", { name: "Choose permissions" }).click();
    await page.getByLabel("Search permissions").fill("change");
    await expect(page.getByRole("checkbox", { name: "See roles" })).toHaveCount(0);
    await page.getByRole("checkbox", { name: "Change roles" }).check();
    await page.getByRole("button", { name: "Create", exact: true }).click();

    await expect
      .poll(() => sent)
      .toEqual([{ name: "Grader", description: null, permissions: ["role.update"] }]);
  });

  test("compares the roles' permissions and goes back to the list", async ({ page }) => {
    await stubPermissions(page, SECTION_PERMISSIONS);
    await stubPermissionList(page, [
      {
        name: "role.read",
        label: "See roles",
        description: "See every role and what it allows.",
        category: "Users & access",
        risks: [],
        requires: [],
        scopes: ["global"],
      },
    ]);
    await page.goto("/dashboard/permissions/roles");

    await page.getByRole("link", { name: "Compare permissions" }).click();
    await expect(page).toHaveURL(/\/dashboard\/permissions\/roles\/compare\/?$/);
    await expect(page.getByText("View only")).toBeVisible();
    await expect(page.getByLabel("Show permissions for")).toHaveValue("Users & access");
    await expect(page.getByRole("row", { name: /See roles/ })).toContainText("Not granted");

    await page.getByRole("button", { name: "See roles" }).click();
    const details = page.getByRole("dialog", { name: "See roles" });
    await expect(
      details.getByText("None yet. Nobody can do this until a role includes it."),
    ).toBeVisible();
    await details.getByRole("button", { name: "Close details" }).click();
    await expect(details).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Roles", exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );

    await page.getByRole("link", { name: "List" }).click();
    await expect(page).toHaveURL(/\/dashboard\/permissions\/roles\/?$/);
    await expect(page.getByText("Course editor")).toBeVisible();
  });

  test("fills the page with the comparison and scrolls it sideways only when the roles do not fit", async ({
    page,
  }) => {
    await stubPermissions(page, SECTION_PERMISSIONS);
    await stubPermissionList(page, [
      {
        name: "role.read",
        label: "See roles",
        description: "See every role and what it allows.",
        category: "Users & access",
        risks: [],
        requires: [],
        scopes: ["global"],
      },
    ]);
    const table = page.getByRole("table", { name: "Users & access" });
    const scrollArea = table.locator("..");
    const getScrollAreaWidths = () =>
      scrollArea.evaluate((area) => ({
        outer: area.getBoundingClientRect().width,
        visible: area.clientWidth,
        content: area.scrollWidth,
      }));

    await page.goto("/dashboard/permissions/roles/compare");
    await expect(table).toBeVisible();
    const pageWidth = await page
      .getByRole("navigation", { name: "Access sections" })
      .evaluate((nav) => nav.getBoundingClientRect().width);
    const withOneRole = await getScrollAreaWidths();
    expect(withOneRole.outer).toBe(pageWidth);
    expect(await table.evaluate((element) => element.clientWidth)).toBe(withOneRole.visible);
    expect(withOneRole.content).toBe(withOneRole.visible);

    await stubRoles(
      page,
      Array.from({ length: 30 }, (_, index) => ({
        ...COURSE_EDITOR,
        id: index + 1,
        name: `Role ${index + 1}`,
      })),
    );
    await page.reload();
    await expect(page.getByRole("columnheader", { name: /Role 30/ })).toBeAttached();
    const withThirtyRoles = await getScrollAreaWidths();
    expect(withThirtyRoles.content).toBeGreaterThan(withThirtyRoles.visible);
  });

  test("opens a role's page from its card", async ({ page }) => {
    await stubPermissions(page, SECTION_PERMISSIONS);
    await stubRole(page, COURSE_EDITOR);
    await stubPermissionList(page, [
      {
        name: "role.read",
        label: "See roles",
        description: "See every role and what it allows.",
        category: "Users & access",
        risks: [],
        requires: [],
        scopes: ["global"],
      },
    ]);
    await page.goto("/dashboard/permissions/roles");

    await page.getByRole("link", { name: "Course editor" }).click();

    await expect(page).toHaveURL(/\/dashboard\/permissions\/roles\/role\/?\?id=1$/);
    await expect(page.getByRole("heading", { name: "Course editor" })).toBeVisible();
    await page.getByRole("button", { name: /Users & access/ }).click();
    await expect(page.getByRole("checkbox", { name: "See roles" })).toBeChecked();
    await expect(
      page.getByRole("navigation", { name: "Breadcrumb" }).getByRole("link", { name: "Roles" }),
    ).toBeVisible();
  });

  test("shows who has a role on its page", async ({ page }) => {
    await stubPermissions(page, SECTION_PERMISSIONS);
    await stubRole(page, COURSE_EDITOR);
    await stubPermissionList(page, []);
    const held = {
      role_id: COURSE_EDITOR.id,
      role_name: COURSE_EDITOR.name,
      assigned_at: "2026-10-20T09:00:00Z",
    };
    const sara = { id: 4, user_id: 9, name: "Sara Ahmed", username: "sara" };
    const csStaff = { id: 2, group_id: 3, group_name: "CS staff" };
    await stubAssignmentsOfRole(
      page,
      COURSE_EDITOR.id,
      [{ ...held, ...sara, scope: "global", scope_object_id: null }],
      [{ ...held, ...csStaff, scope: "plugin", scope_object_id: "openedx" }],
    );
    await page.goto("/dashboard/permissions/roles/role?id=1");

    await page.getByRole("tab", { name: "Assignees" }).click();

    const rows = page
      .getByRole("table", { name: "Groups and people with this role" })
      .locator("tbody")
      .getByRole("row");
    await expect(rows.nth(0)).toContainText("CS staff");
    await expect(rows.nth(0)).toContainText("Plugin ·");
    await expect(rows.nth(1)).toContainText("Sara Ahmed");
    await expect(rows.nth(1)).toContainText("Whole platform");
  });

  test("removes a role from a person on its page", async ({ page }) => {
    await stubPermissions(page, [...SECTION_PERMISSIONS, "role.revoke"]);
    await stubRole(page, COURSE_EDITOR);
    await stubPermissionList(page, []);
    const sara = {
      id: 4,
      user_id: 9,
      name: "Sara Ahmed",
      username: "sara",
      role_id: COURSE_EDITOR.id,
      role_name: COURSE_EDITOR.name,
      scope: "global",
      scope_object_id: null,
      assigned_at: "2026-10-20T09:00:00Z",
    };
    await stubAssignmentsOfRole(page, COURSE_EDITOR.id, [sara], []);
    let revoked: unknown;
    await page.route("**/api/v1/permissions/roles/1/assignments/users", (route) => {
      revoked = route.request().postDataJSON();
      return route.fulfill({ status: 204 });
    });
    await page.goto("/dashboard/permissions/roles/role?id=1");
    await page.getByRole("tab", { name: "Assignees" }).click();

    await page.getByRole("button", { name: "Revoke role from Sara Ahmed" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Revoke" }).click();

    await expect(page.getByText("No one has this role yet.")).toBeVisible();
    expect(revoked).toEqual({ assignment_ids: [sara.id] });
  });

  test("saves the permissions checked on a role's page", async ({ page }) => {
    await stubPermissions(page, [...SECTION_PERMISSIONS, "role.update"]);
    await stubRole(page, COURSE_EDITOR);
    await stubPermissionList(page, [
      {
        name: "role.read",
        label: "See roles",
        description: "See every role and what it allows.",
        category: "Users & access",
        risks: [],
        requires: [],
        scopes: ["global"],
      },
      {
        name: "role.update",
        label: "Edit roles",
        description: "Choose what a role allows.",
        category: "Users & access",
        risks: ["delegates_access"],
        requires: [],
        scopes: ["global"],
      },
    ]);
    const sent: unknown[] = [];
    await page.route("**/api/v1/permissions/roles/1/permissions", (route) => {
      sent.push(route.request().postDataJSON());
      return route.fulfill({
        json: {
          ...COURSE_EDITOR,
          permissions: ["role.read", "role.update"],
          risks: ["delegates_access"],
        },
      });
    });
    await page.goto("/dashboard/permissions/roles/role?id=1");

    const save = page.getByRole("button", { name: "Save changes" });
    await expect(save).toBeDisabled();
    await page.getByRole("button", { name: /Users & access/ }).click();
    await page.getByRole("checkbox", { name: "Edit roles" }).check();
    await save.click();

    await expect.poll(() => sent).toEqual([{ permissions: ["role.read", "role.update"] }]);
    await expect(page.getByText("Can give others access").first()).toBeVisible();
    await expect(save).toBeDisabled();
  });

  test("edits a role's name and description on its page", async ({ page }) => {
    const role = { ...COURSE_EDITOR, permissions: [] };
    await stubPermissions(page, [...SECTION_PERMISSIONS, "role.update"]);
    await stubRole(page, role);
    await stubPermissionList(page, []);
    const sent: unknown[] = [];
    await page.route("**/api/v1/permissions/roles/1", (route) => {
      if (route.request().method() !== "PATCH") return route.fallback();
      sent.push(route.request().postDataJSON());
      return route.fulfill({ json: { ...role, name: "Course reviewer" } });
    });
    await page.goto("/dashboard/permissions/roles/role?id=1");

    await page.getByRole("button", { name: "Edit" }).click();
    await page.getByLabel("Name").fill("Course reviewer");
    await page.getByRole("button", { name: "Save", exact: true }).click();

    await expect.poll(() => sent).toEqual([{ name: "Course reviewer" }]);
    await expect(page.getByRole("heading", { level: 1, name: "Course reviewer" })).toBeVisible();
  });

  test("duplicates a role from its page, then deletes the duplicate", async ({ page }) => {
    const duplicate = { ...COURSE_EDITOR, id: 2, name: "Course editor duplicate" };
    await stubPermissions(page, [
      ...SECTION_PERMISSIONS,
      "role.create",
      "role.update",
      "role.delete",
    ]);
    await stubRole(page, COURSE_EDITOR);
    await stubRole(page, duplicate);
    await stubPermissionList(page, [
      {
        name: "role.read",
        label: "See roles",
        description: "See every role and what it allows.",
        category: "Users & access",
        risks: [],
        requires: [],
        scopes: ["global"],
      },
    ]);
    const created: unknown[] = [];
    await page.route("**/api/v1/permissions/roles", (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      created.push(route.request().postDataJSON());
      return route.fulfill({ status: 201, json: duplicate });
    });
    let deleted = false;
    await page.route("**/api/v1/permissions/roles/2", (route) => {
      if (route.request().method() !== "DELETE") return route.fallback();
      deleted = true;
      return route.fulfill({ status: 204 });
    });
    await page.goto("/dashboard/permissions/roles/role?id=1");

    await page.getByRole("button", { name: "Duplicate" }).click();
    await page.getByLabel("Name").fill("Course editor duplicate");
    await page.getByRole("button", { name: "Create", exact: true }).click();
    await expect
      .poll(() => created)
      .toEqual([
        {
          name: "Course editor duplicate",
          description: "Edits courses",
          duplicate_of: 1,
        },
      ]);
    await expect(page).toHaveURL(/\/dashboard\/permissions\/roles\/role\/?\?id=2$/);

    await page.getByRole("button", { name: "Delete" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
    await expect.poll(() => deleted).toBe(true);
    await expect(page).toHaveURL(/\/dashboard\/permissions\/roles\/?$/);
  });

  for (const missing of SECTION_PERMISSIONS) {
    test(`without ${missing} there is no entry and the URL shows no access`, async ({ page }) => {
      await stubPermissions(
        page,
        SECTION_PERMISSIONS.filter((permission) => permission !== missing),
      );
      await openDashboard(page);
      await expect(page.getByRole("link", { name: "Access & permissions" })).toHaveCount(0);

      await page.goto("/dashboard/permissions/roles");
      await expect(
        page.getByRole("heading", { name: "You don't have access to this page" }),
      ).toBeVisible();
      await expect(page.getByText("Course editor")).toHaveCount(0);
    });
  }
});
