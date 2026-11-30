import { useCallback, useRef, useState } from "react";
import { listPermissions } from "@/core/permissions/client";
import type { PermissionResponse } from "@/core/permissions/types";
import type { PermissionCheckQuery } from "@/lib/permissions/client";
import { usePermissionChecks } from "@/lib/permissions/hooks";

/**
 * What the signed-in user may do with roles, answered by one request: create one, delete the role
 * `roleId` and change it, or delete roles in general when no role is named. Creating needs
 * `role.update` everywhere as well as `role.create`, since a new role can start with permissions.
 * Each is false until the answer arrives, and `canChange` stays false when no role is named.
 */
export function useRoleAccess(
  token: string | null,
  roleId?: number,
): { canCreate: boolean; canChange: boolean; canDelete: boolean } {
  const scopeObjectId = roleId === undefined ? undefined : String(roleId);
  const checks: PermissionCheckQuery[] = [
    { permission: "role.create", scope: "global" },
    { permission: "role.update", scope: "global" },
    { permission: "role.delete", scope: "role", scopeObjectId },
  ];
  if (roleId !== undefined) {
    checks.push({ permission: "role.update", scope: "role", scopeObjectId });
  }
  const [createAllowed, changeAllAllowed, deleteAllowed, changeAllowed = false] =
    usePermissionChecks(token, checks).map((access) => access === "allowed");
  return {
    canCreate: createAllowed && changeAllAllowed,
    canChange: changeAllowed,
    canDelete: deleteAllowed,
  };
}

/** Where the full permission list stands: not asked for yet, in flight, failed, or loaded. */
export type PermissionListState =
  | { status: "idle" | "loading" | "failed" }
  | { status: "loaded"; permissions: PermissionResponse[] };

/**
 * Every declared permission, loaded the first time `load` is called with a token; idle until then.
 * Later calls do nothing once the list is loading or loaded, so a caller can call `load` whenever it
 * needs the list; after a failure, the next call asks again.
 */
export function usePermissionList(token: string | null): {
  permissionList: PermissionListState;
  load: () => void;
} {
  const [permissionList, setPermissionList] = useState<PermissionListState>({ status: "idle" });
  // A ref, not the state: two calls before a re-render must still ask once.
  const requested = useRef(false);

  const load = useCallback(() => {
    if (requested.current || !token) return;
    requested.current = true;
    setPermissionList({ status: "loading" });
    listPermissions(token)
      .then((permissions) => setPermissionList({ status: "loaded", permissions }))
      .catch((error: unknown) => {
        console.error("Loading the permissions failed:", error);
        requested.current = false;
        setPermissionList({ status: "failed" });
      });
  }, [token]);

  return { permissionList, load };
}
