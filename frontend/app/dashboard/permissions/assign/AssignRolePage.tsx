"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Forbidden } from "@/core/components/layout/Forbidden";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { Select } from "@/core/components/ui/Select";
import { Spinner } from "@/core/components/ui/Spinner";
import { createRole } from "@/core/permissions/client";
import { PermissionsBreadcrumb } from "@/core/permissions/components/layout/PermissionsBreadcrumb";
import { CreateRoleDialog } from "@/core/permissions/components/ui/CreateRoleDialog";
import { RolePicker } from "@/core/permissions/components/ui/RolePicker";
import { UserPicker } from "@/core/permissions/components/ui/UserPicker";
import { useRoleAccess } from "@/core/permissions/hooks";
import { PEOPLE_PATH } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { GroupResponse, RoleCreate, RoleResponse } from "@/core/permissions/types";
import type { UserSummary } from "@/core/users/client";
import type { PermissionCheckQuery } from "@/lib/permissions/client";
import { usePermissionChecks } from "@/lib/permissions/hooks";
import { useRolesAndGroups } from "./hooks";

/**
 * What opening the page takes: every one of these checks must pass. An object-bearing scope without
 * an object id asks about any of its objects.
 */
const ASSIGN_ROLE_CHECKS: PermissionCheckQuery[] = [
  { permission: "role.assign", scope: "role" },
  { permission: "role.read", scope: "role" },
  { permission: "user.read", scope: "global" },
  { permission: "group.read", scope: "group" },
];

/** The steps of giving a role, in order. */
const STEPS = ["who", "where", "done"] as const;

/** The Users / Groups switch's buttons, unselected and selected. */
const SEGMENT =
  "min-h-8 rounded-md px-3 text-sm font-medium text-muted-foreground hover:text-foreground";
const SELECTED_SEGMENT =
  "min-h-8 rounded-md bg-card px-3 text-sm font-semibold text-foreground shadow-sm";

/**
 * Picks who gets a role, several users or one group, and which role they get. Shows the no-access
 * page to anyone without the permissions it needs.
 */
export default function AssignRolePage() {
  const t = useTranslations("permissions.assign");
  const tPermissions = useTranslations("permissions");
  const format = useFormatter();
  const { token } = useAuth();
  const access = usePermissionChecks(token, ASSIGN_ROLE_CHECKS);
  const { canCreate } = useRoleAccess(token);
  const rolesAndGroups = useRolesAndGroups();
  const [step, setStep] = useState<(typeof STEPS)[number]>("who");
  const [assignTo, setAssignTo] = useState<"users" | "groups">("users");
  const [users, setUsers] = useState<UserSummary[]>([]);
  const [group, setGroup] = useState<GroupResponse | null>(null);
  const [role, setRole] = useState<RoleResponse | null>(null);
  const [creatingRole, setCreatingRole] = useState(false);
  const [createdRoles, setCreatedRoles] = useState<RoleResponse[]>([]);

  if (access.includes("denied")) return <Forbidden />;
  if (rolesAndGroups.status === "failed") {
    return <Alert severity="error">{t("loadFailed")}</Alert>;
  }
  if (rolesAndGroups.status !== "loaded" || access.includes("checking")) {
    return (
      <div role="status" aria-label={t("loading")} className="flex justify-center py-24">
        <Spinner />
      </div>
    );
  }

  const roles = [...rolesAndGroups.roles, ...createdRoles];
  // The default roles are not offered, since giving them changes nothing.
  const offeredRoles = roles.filter((offered) => !offered.is_default);
  const defaultRoleNames = roles
    .filter((offered) => offered.is_default)
    .map((offered) => formatRoleName(offered.name));
  const { groups } = rolesAndGroups;
  const hasAssignee = assignTo === "users" ? users.length > 0 : group !== null;

  const create = async (newRole: RoleCreate) => {
    if (!token) throw new Error("not signed in");
    const created = await createRole(token, newRole);
    setCreatedRoles((current) => [...current, created]);
    setRole(created);
  };
  const createRoleButton = (chunks: ReactNode) => (
    <button
      type="button"
      onClick={() => setCreatingRole(true)}
      className="font-medium text-primary-700 underline hover:text-primary-800"
    >
      {chunks}
    </button>
  );

  return (
    <div className="mx-auto max-w-4xl">
      <PermissionsBreadcrumb
        parent={{ href: PEOPLE_PATH, label: tPermissions("nav.people") }}
        current={t("title")}
      />
      <header className="mt-3 space-y-2">
        <h1 className="text-2xl font-bold text-foreground sm:text-3xl">{t("title")}</h1>
        <p className="text-sm text-muted-foreground">{t("subtitle")}</p>
      </header>
      <ol
        aria-label={t("steps.label")}
        className="mt-7 flex flex-wrap gap-3 rounded-xl border border-border bg-surface-variant/40 px-4 py-2.5 text-sm"
      >
        {STEPS.map((name, index) => (
          <li
            key={name}
            aria-current={name === step ? "step" : undefined}
            className={
              name === step
                ? "flex flex-1 basis-44 items-center gap-2 font-semibold text-foreground"
                : "flex flex-1 basis-44 items-center gap-2 font-medium text-muted-foreground"
            }
          >
            <span
              className={
                name === step
                  ? "flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-foreground text-xs font-bold text-background"
                  : "flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-border bg-card text-xs font-bold"
              }
            >
              {index + 1}
            </span>
            {t(`steps.${name}`)}
          </li>
        ))}
      </ol>

      {step === "who" && (
        <>
          <section aria-labelledby="assign-who" className="mt-7 space-y-4">
            <h2 id="assign-who" className="text-lg font-semibold text-foreground">
              {t("who.heading")}
            </h2>
            <div
              role="group"
              aria-label={t("who.heading")}
              className="inline-flex gap-1 rounded-lg bg-surface-variant p-0.5"
            >
              <button
                type="button"
                aria-pressed={assignTo === "users"}
                onClick={() => setAssignTo("users")}
                className={assignTo === "users" ? SELECTED_SEGMENT : SEGMENT}
              >
                {t("who.users")}
              </button>
              <button
                type="button"
                aria-pressed={assignTo === "groups"}
                onClick={() => setAssignTo("groups")}
                className={assignTo === "groups" ? SELECTED_SEGMENT : SEGMENT}
              >
                {t("who.groups")}
              </button>
            </div>
            {assignTo === "users" ? (
              <UserPicker selected={users} onChange={setUsers} />
            ) : groups.length === 0 ? (
              <p className="text-sm text-muted-foreground">{tPermissions("groups.empty")}</p>
            ) : (
              <div className="max-w-xl space-y-1.5">
                <Select
                  label={t("who.groupLabel")}
                  placeholder={t("who.groupPlaceholder")}
                  options={groups.map((each) => ({ value: String(each.id), label: each.name }))}
                  value={group ? String(group.id) : ""}
                  onChange={(event) =>
                    setGroup(groups.find((each) => String(each.id) === event.target.value) ?? null)
                  }
                />
                <p className="text-sm text-muted-foreground">{t("who.groupNote")}</p>
              </div>
            )}
          </section>
          <section aria-labelledby="assign-role" className="mt-8 space-y-3">
            <h2 id="assign-role" className="text-lg font-semibold text-foreground">
              {t("role.heading")}
            </h2>
            <RolePicker roles={offeredRoles} selected={role} onSelect={setRole} />
            <p className="flex max-w-xl flex-wrap gap-x-1 text-[13px] text-muted-foreground">
              {defaultRoleNames.length > 0 && (
                <span>
                  {t("role.defaultRolesNote", {
                    roles: format.list(defaultRoleNames),
                    count: defaultRoleNames.length,
                  })}
                </span>
              )}
              {canCreate && <span>{t.rich("role.createRole", { button: createRoleButton })}</span>}
            </p>
          </section>
          <CreateRoleDialog
            open={creatingRole}
            roles={roles}
            onCreate={create}
            onClose={() => setCreatingRole(false)}
          />
        </>
      )}

      <div className="mt-8 flex flex-wrap items-center gap-3 border-t border-border pt-5">
        <Button asChild variant="ghost" size="sm" className="border border-border">
          <Link href={PEOPLE_PATH}>{tPermissions("roles.cancel")}</Link>
        </Button>
        {step === "who" ? (
          <Button
            key="next"
            size="sm"
            className="ml-auto"
            disabled={!hasAssignee || role === null}
            onClick={() => setStep("where")}
          >
            {t("next")}
          </Button>
        ) : (
          <Button key="back" variant="ghost" size="sm" onClick={() => setStep("who")}>
            {t("back")}
          </Button>
        )}
      </div>
    </div>
  );
}
