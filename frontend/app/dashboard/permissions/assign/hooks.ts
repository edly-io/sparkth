"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/core/auth/hooks";
import {
  assignRoleToGroups,
  assignRoleToUsers,
  listGroups,
  listRoles,
} from "@/core/permissions/client";
import type { GroupResponse, RoleResponse, ScopeChoice } from "@/core/permissions/types";
import { isNotFoundError } from "@/lib/api/errors";

/** Who a role is given to: several users or several groups. */
export type AssignTo = "users" | "groups";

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

/** Who a role is given to: several users or several groups. */
export type AssignTo = "users" | "groups";

/** Where giving a role stands; `outdated` means something picked has changed or no longer exists. */
type AssignStatus = "idle" | "saving" | "failed" | "outdated";

/** Gives a role to users or to groups at one scope; `assign` answers whether it worked. */
export function useAssignRole(): {
  status: AssignStatus;
  assign: (
    roleId: number,
    assignTo: AssignTo,
    ids: number[],
    scope: ScopeChoice,
  ) => Promise<boolean>;
  reset: () => void;
} {
  const { token } = useAuth();
  const [status, setStatus] = useState<AssignStatus>("idle");

  const assign = async (roleId: number, assignTo: AssignTo, ids: number[], scope: ScopeChoice) => {
    setStatus("saving");
    try {
      if (!token) throw new Error("not signed in");
      await (assignTo === "users" ? assignRoleToUsers : assignRoleToGroups)(
        token,
        roleId,
        ids,
        scope,
      );
      setStatus("idle");
      return true;
    } catch (error) {
      console.error("Assigning the role failed:", error);
      setStatus(isNotFoundError(error) ? "outdated" : "failed");
      return false;
    }
  };

  return { status, assign, reset: () => setStatus("idle") };
}
