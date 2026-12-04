"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/core/auth/hooks";
import { listGroups, listRoles } from "@/core/permissions/client";
import type { GroupResponse, RoleResponse } from "@/core/permissions/types";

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
