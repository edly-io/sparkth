"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/core/auth/hooks";
import { listRoleAssignments } from "@/core/permissions/client";
import type { RoleAssignmentResponse } from "@/core/permissions/types";

/** What the People & access tab has loaded so far. */
export type RoleAssignmentPage =
  | { status: "loading" | "failed" }
  | { status: "loaded"; assignments: RoleAssignmentResponse[] };

/** Loads the first page of role assignments with the signed-in user's token. */
export function useRoleAssignmentPage(): RoleAssignmentPage {
  const { token } = useAuth();
  const [page, setPage] = useState<RoleAssignmentPage>({ status: "loading" });

  useEffect(() => {
    setPage({ status: "loading" });
    if (!token) return;
    let active = true;
    listRoleAssignments(token)
      .then(({ assignments }) => {
        if (active) setPage({ status: "loaded", assignments });
      })
      .catch((error: unknown) => {
        console.error("Loading the role assignments failed:", error);
        if (active) setPage({ status: "failed" });
      });
    return () => {
      active = false;
    };
  }, [token]);

  return page;
}
