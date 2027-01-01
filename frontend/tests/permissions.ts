import { vi } from "vitest";
import { checkPermissions } from "@/lib/permissions/client";
import type { PermissionName } from "@/lib/permissions/names";

/**
 * Answers every permission check as allowed, except the refused permissions.
 *
 * @param refused The permissions to answer as refused.
 */
export function answerPermissionChecks(refused: PermissionName[] = []) {
  // Works only while the test mocks `@/lib/permissions/client`.
  vi.mocked(checkPermissions).mockImplementation((_token, checks) =>
    Promise.resolve(checks.map(({ permission }) => !refused.includes(permission))),
  );
}
