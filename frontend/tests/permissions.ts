import { vi } from "vitest";
import { checkPermissions } from "@/lib/permissions/client";

/**
 * Answers every permission check as allowed, except the `refused` permissions. The test must mock
 * `@/lib/permissions/client`.
 */
export function answerPermissionChecks(refused: string[] = []) {
  vi.mocked(checkPermissions).mockImplementation((_token, checks) =>
    Promise.resolve(checks.map(({ permission }) => !refused.includes(permission))),
  );
}
