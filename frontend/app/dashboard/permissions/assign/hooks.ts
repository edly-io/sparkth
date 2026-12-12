"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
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

/** Assigns a role to users or to groups at one scope; `assign` answers whether it worked. */
export function useAssignRole(): {
  isSaving: boolean;
  /** What to tell the user when assigning failed, or null. */
  error: string | null;
  assign: (
    roleId: number,
    assigneeType: AssigneeType,
    ids: number[],
    scope: Scope,
  ) => Promise<boolean>;
  reset: () => void;
} {
  const t = useTranslations("permissions.assign.errors");
  const { token } = useAuth();
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const assign = async (
    roleId: number,
    assigneeType: AssigneeType,
    ids: number[],
    scope: Scope,
  ) => {
    if (!token) throw new Error("not signed in");
    const send = assigneeType === "users" ? assignRoleToUsers : assignRoleToGroups;
    setIsSaving(true);
    setError(null);
    try {
      await send(token, roleId, ids, scope);
      return true;
    } catch (caught) {
      console.error("Assigning the role failed:", caught);
      const apiError = caught instanceof ApiRequestError ? caught : null;
      if (apiError?.status === 404) {
        setError(t("notFound"));
      } else if (apiError?.status === 403) {
        setError(t("refused"));
      } else if (apiError?.status === 409) {
        setError(t("alreadyAssigned"));
      } else if (apiError?.status === 422) {
        setError(t("notAllowedAtScope"));
      } else {
        setError(t("failed"));
      }
      return false;
    } finally {
      setIsSaving(false);
    }
  };

  return { isSaving, error, assign, reset: () => setError(null) };
}
