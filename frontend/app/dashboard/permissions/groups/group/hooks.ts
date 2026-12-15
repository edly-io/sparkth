"use client";

import { useEffect, useState } from "react";
import { ApiRequestError } from "@/lib/api";
import { useAuth } from "@/core/auth/hooks";
import { getGroup } from "@/core/permissions/client";
import type { GroupResponse } from "@/core/permissions/types";

type GroupState =
  | { status: "loading" | "missing" | "failed" }
  | { status: "loaded"; group: GroupResponse };

/**
 * Loads the group `groupId`. The group is missing when `groupId` is null, when there is no such
 * group, and when the signed-in user may not read it.
 */
export function useGroup(groupId: number | null): GroupState {
  const { token } = useAuth();
  const [state, setState] = useState<GroupState>({ status: "loading" });

  useEffect(() => {
    if (groupId === null) {
      setState({ status: "missing" });
      return;
    }
    setState({ status: "loading" });
    if (!token) return;
    let active = true;
    getGroup(token, groupId)
      .then((group) => {
        if (active) setState({ status: "loaded", group });
      })
      .catch((error: unknown) => {
        if (!active) return;
        // A group the signed-in user may not read is refused, and is shown as missing too.
        if (error instanceof ApiRequestError && (error.status === 403 || error.status === 404)) {
          setState({ status: "missing" });
          return;
        }
        console.error("Loading the group failed:", error);
        setState({ status: "failed" });
      });
    return () => {
      active = false;
    };
  }, [token, groupId]);

  return state;
}
