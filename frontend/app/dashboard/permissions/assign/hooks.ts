"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/core/auth/hooks";
import {
  assignRoleToGroups,
  assignRoleToUsers,
  listGroups,
  listRoles,
} from "@/core/permissions/client";
import type { AssigneeType, GroupResponse, RoleResponse, Scope } from "@/core/permissions/types";
import { ApiRequestError } from "@/lib/api/errors";

/** Where loading the roles and groups stands: in flight, failed, or loaded with both lists. */
type RolesAndGroupsState =
  | { status: "loading" | "failed" }
  | { status: "loaded"; roles: RoleResponse[]; groups: GroupResponse[] };

/** Loads the roles and the groups together, and fails if either fails. */
export function useRolesAndGroups(): RolesAndGroupsState {
  const { token } = useAuth();
  const [rolesAndGroups, setRolesAndGroups] = useState<RolesAndGroupsState>({ status: "loading" });

  useEffect(() => {
    setRolesAndGroups({ status: "loading" });
    if (!token) return;
    let active = true;
    Promise.all([listRoles(token), listGroups(token)])
      .then(([roles, groups]) => {
        if (active) setRolesAndGroups({ status: "loaded", roles, groups });
      })
      .catch((error: unknown) => {
        console.error("Loading the roles and groups to assign failed:", error);
        if (active) setRolesAndGroups({ status: "failed" });
      });
    return () => {
      active = false;
    };
  }, [token]);

  return rolesAndGroups;
}

/**
 * Where assigning a role stands; `notFound` means the role, or a user or group picked, no longer
 * exists, `refused` that the signed-in user may not assign this role, and `invalid` that the API
 * cannot take the assignment as it is.
 */
type AssignStatus = "idle" | "saving" | "failed" | "notFound" | "refused" | "invalid";

/** Assigns a role to users or to groups at one scope; `assign` answers whether it worked. */
export function useAssignRole(): {
  status: AssignStatus;
  /** The API's reason while the status is `invalid`. */
  invalidReason: string;
  assign: (
    roleId: number,
    assigneeType: AssigneeType,
    ids: number[],
    scope: Scope,
  ) => Promise<boolean>;
  reset: () => void;
} {
  const { token } = useAuth();
  const [status, setStatus] = useState<AssignStatus>("idle");
  const [invalidReason, setInvalidReason] = useState("");

  const assign = async (
    roleId: number,
    assigneeType: AssigneeType,
    ids: number[],
    scope: Scope,
  ) => {
    if (!token) throw new Error("not signed in");
    const send = assigneeType === "users" ? assignRoleToUsers : assignRoleToGroups;
    setStatus("saving");
    try {
      await send(token, roleId, ids, scope);
      setStatus("idle");
      return true;
    } catch (error) {
      console.error("Assigning the role failed:", error);
      const apiError = error instanceof ApiRequestError ? error : null;
      if (apiError?.status === 404) {
        setStatus("notFound");
      } else if (apiError?.status === 403) {
        setStatus("refused");
      } else if (apiError?.status === 422) {
        setInvalidReason(apiError.message);
        setStatus("invalid");
      } else {
        setStatus("failed");
      }
      return false;
    }
  };

  return { status, invalidReason, assign, reset: () => setStatus("idle") };
}
