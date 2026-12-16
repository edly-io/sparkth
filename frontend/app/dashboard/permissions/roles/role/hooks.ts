"use client";

import { useEffect } from "react";
import { useAuth } from "@/core/auth/hooks";
import { getRole, setRolePermissions, updateRoleDetails } from "@/core/permissions/client";
import { useLoadById } from "@/core/permissions/hooks";
import type { RoleResponse, RoleUpdate } from "@/core/permissions/types";

type SaveStatus = "idle" | "saving" | "saved" | "failed";

/** How long "Saved" shows after a save, in milliseconds. */
const SAVED_MESSAGE_MS = 3000;

/**
 * A loaded role being edited. `checked` starts as every permission the role holds, including any
 * that is no longer declared, so saving keeps those. `saveStatus` says where saving the checked
 * ones stands.
 */
type RoleEdits = { role: RoleResponse; checked: ReadonlySet<string>; saveStatus: SaveStatus };

type LoadedRole = { status: "loaded" } & RoleEdits;

type RoleState = { status: "loading" | "missing" | "failed" } | LoadedRole;

/** A role's page: the role, the permissions checked on it, and saving them or its details. */
export interface RoleEditor {
  /**
   * The role once loaded; "missing" when there is no such role or the signed-in user may not read
   * it, "failed" when loading fails.
   */
  state: RoleState;
  /** Whether the permissions checked differ from the ones the role holds. */
  changed: boolean;
  /** Checks exactly `checked`, clearing what the last save reported. */
  setChecked: (checked: ReadonlySet<string>) => void;
  /**
   * Saves the permissions checked and shows the saved role, reporting the outcome as `saveStatus`:
   * "saved" for a few seconds, or "failed" with the checked ones kept.
   */
  saveChecked: () => Promise<void>;
  /** Changes the role's name, its description or both and shows the result; rejects on failure. */
  saveDetails: (details: RoleUpdate) => Promise<void>;
}

/**
 * Loads the role `roleId` with its own permissions checked, and saves the ones checked since or a
 * change to its name and description.
 * There is no such role when `roleId` is null.
 */
export function useRoleEditor(roleId: number | null): RoleEditor {
  const { token } = useAuth();
  const { state: loaded, update } = useLoadById(token, roleId, loadRoleEdits, "role");
  const state: RoleState =
    loaded.status === "loaded" ? { status: "loaded", ...loaded.value } : loaded;

  const saveStatus = state.status === "loaded" ? state.saveStatus : "idle";
  useEffect(() => {
    if (saveStatus !== "saved") return;
    const timer = setTimeout(
      () =>
        update((current) =>
          current.saveStatus === "saved" ? { ...current, saveStatus: "idle" } : current,
        ),
      SAVED_MESSAGE_MS,
    );
    return () => clearTimeout(timer);
  }, [saveStatus, update]);

  // Applies `next` only while the role `shownRoleId` is still on show, so a save finishing after
  // another role was opened changes nothing.
  const updateRole = (shownRoleId: number, next: (current: RoleEdits) => RoleEdits) =>
    update((current) => (current.role.id === shownRoleId ? next(current) : current));

  const setChecked = (checked: ReadonlySet<string>) => {
    if (state.status !== "loaded") throw new Error("The role is not loaded");
    update((current) => ({ ...current, checked, saveStatus: "idle" }));
  };

  const saveChecked = async () => {
    if (state.status !== "loaded") throw new Error("The role is not loaded");
    const { role, checked } = state;
    update((current) => ({ ...current, saveStatus: "saving" }));
    try {
      if (!token) throw new Error("not signed in");
      const savedRole = await setRolePermissions(token, role.id, [...checked]);
      updateRole(role.id, () => getRoleEdits(savedRole, "saved"));
    } catch (error) {
      console.error("Saving the role's permissions failed:", error);
      updateRole(role.id, (current) => ({ ...current, saveStatus: "failed" }));
    }
  };

  const saveDetails = async (details: RoleUpdate) => {
    if (state.status !== "loaded") throw new Error("The role is not loaded");
    if (!token) throw new Error("not signed in");
    const { role } = state;
    const updatedRole = await updateRoleDetails(token, role.id, details);
    updateRole(role.id, (current) => ({ ...current, role: updatedRole }));
  };

  return {
    state,
    changed: state.status === "loaded" && hasChanges(state),
    setChecked,
    saveChecked,
    saveDetails,
  };
}

/** Loads the role `roleId`, ready to edit with nothing changed yet. */
async function loadRoleEdits(token: string, roleId: number): Promise<RoleEdits> {
  return getRoleEdits(await getRole(token, roleId), "idle");
}

/** A role just loaded or saved: every permission it holds checked, and `saveStatus` as given. */
function getRoleEdits(role: RoleResponse, saveStatus: SaveStatus): RoleEdits {
  return { role, checked: new Set(role.permissions), saveStatus };
}

/** Whether the permissions checked differ from the ones the role holds. */
function hasChanges({ role, checked }: RoleEdits): boolean {
  const held = new Set(role.permissions);
  return checked.size !== held.size || [...checked].some((permission) => !held.has(permission));
}
