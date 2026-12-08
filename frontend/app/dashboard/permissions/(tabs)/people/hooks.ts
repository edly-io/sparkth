"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/core/auth/hooks";
import { listRoles } from "@/core/permissions/client";
import type { RoleResponse } from "@/core/permissions/types";

/** The roles to filter by: none until they load, and none, with `failed` set, if loading them fails. */
export function useRoleOptions(): { roles: RoleResponse[]; failed: boolean } {
  const { token } = useAuth();
  const [roles, setRoles] = useState<RoleResponse[]>([]);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!token) return;
    let active = true;
    listRoles(token)
      .then((loaded) => {
        if (active) setRoles(loaded);
      })
      .catch((error: unknown) => {
        console.error("Loading the roles to filter by failed:", error);
        if (active) setFailed(true);
      });
    return () => {
      active = false;
    };
  }, [token]);

  return { roles, failed };
}
