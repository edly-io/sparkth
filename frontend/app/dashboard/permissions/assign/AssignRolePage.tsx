"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Forbidden } from "@/core/components/layout/Forbidden";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { Spinner } from "@/core/components/ui/Spinner";
import { PermissionsBreadcrumb } from "@/core/permissions/components/layout/PermissionsBreadcrumb";
import { ScopePicker } from "@/core/permissions/components/ui/ScopePicker";
import { usePermissionList, useRoleAccess } from "@/core/permissions/hooks";
import { ASSIGNMENT_STEPS } from "@/core/permissions/constants";
import { PEOPLE_AND_ACCESS_PATH } from "@/core/permissions/paths";
import { getRoleScopes } from "@/core/permissions/permissionList";
import { isScopeComplete } from "@/core/permissions/scopes";
import { ASSIGN_ROLE_CHECKS } from "@/core/permissions/section";
import type {
  AssignmentStep,
  AssigneeType,
  GroupResponse,
  RoleResponse,
  Scope,
  SelectedUser,
} from "@/core/permissions/types";
import { usePluginContext } from "@/core/plugins/context";
import { usePermissionChecks } from "@/lib/permissions/hooks";
import { AssignedNotice } from "./AssignedNotice";
import { useAssignRole, useRolesAndGroups } from "./hooks";
import { RoleStep } from "./RoleStep";
import { StepList } from "./StepList";
import { AssigneeStep } from "./AssigneeStep";

/**
 * The page that assigns a role to users or groups, step by step.
 * Shows the no-access page to anyone without the permissions it needs.
 */
export default function AssignRolePage() {
  const t = useTranslations("permissions");
  const { token } = useAuth();
  const access = usePermissionChecks(token, ASSIGN_ROLE_CHECKS);
  const { canCreate } = useRoleAccess(token);
  const rolesAndGroups = useRolesAndGroups();
  const assignment = useAssignRole();
  const { permissionList, load: loadPermissionList } = usePermissionList(token);
  const { plugins, loading: pluginsLoading, error: pluginsError } = usePluginContext();
  const [step, setStep] = useState<AssignmentStep>("who");
  const [assigneeType, setAssigneeType] = useState<AssigneeType>("users");
  const [users, setUsers] = useState<SelectedUser[]>([]);
  const [groups, setGroups] = useState<GroupResponse[]>([]);
  // The role is kept by id and looked up among the offered roles, the ones created here included.
  const [roleId, setRoleId] = useState<number | null>(null);
  const [scope, setScope] = useState<Scope | null>(null);
  const [createdRoles, setCreatedRoles] = useState<RoleResponse[]>([]);
  const stepHeading = useRef<HTMLHeadingElement>(null);
  const isFirstRender = useRef(true);

  useEffect(loadPermissionList, [loadPermissionList]);

  // The button that changed the step is gone, so focus moves to the new step's heading.
  useEffect(() => {
    if (isFirstRender.current) {
      isFirstRender.current = false;
      return;
    }
    stepHeading.current?.focus();
  }, [step]);

  if (access.includes("denied")) return <Forbidden />;
  if (rolesAndGroups.status === "failed" || permissionList.status === "failed") {
    return <Alert severity="error">{t("assign.loadFailed")}</Alert>;
  }
  if (
    rolesAndGroups.status !== "loaded" ||
    permissionList.status !== "loaded" ||
    pluginsLoading ||
    access.includes("checking")
  ) {
    return (
      <div role="status" aria-label={t("assign.loading")} className="flex justify-center py-24">
        <Spinner />
      </div>
    );
  }

  const roles = [...rolesAndGroups.roles, ...createdRoles];
  const role = roles.find((offered) => offered.id === roleId && !offered.is_default) ?? null;
  const assignees = assigneeType === "users" ? users : groups;
  const stepIndex = ASSIGNMENT_STEPS.indexOf(step);
  const stepHeadings: Record<Exclude<AssignmentStep, "done">, string> = {
    who: t("assign.assignee.heading"),
    role: t("assign.role.heading"),
    where: t("assign.steps.where"),
  };

  const assignRole = async () => {
    // The button is only enabled with a role and a complete scope.
    if (!role || !isScopeComplete(scope)) throw new Error("nothing to assign yet");
    const ids = assignees.map(({ id }) => id);
    if (await assignment.assign(role.id, assigneeType, ids, scope)) setStep("done");
  };

  return (
    <div className="mx-auto max-w-4xl">
      <PermissionsBreadcrumb
        parent={{ href: PEOPLE_AND_ACCESS_PATH, label: t("nav.people") }}
        current={t("assign.title")}
      />
      <header className="mt-3 space-y-2">
        <h1 className="text-2xl font-bold text-foreground sm:text-3xl">{t("assign.title")}</h1>
        <p className="text-sm text-muted-foreground">{t("assign.subtitle")}</p>
      </header>
      <StepList current={step} />

      {step !== "done" && (
        <section aria-labelledby="assign-step" className="mt-7 space-y-4">
          <div className="space-y-1">
            <h2
              id="assign-step"
              ref={stepHeading}
              tabIndex={-1}
              className="text-lg font-semibold text-foreground outline-none"
            >
              {stepHeadings[step]}
            </h2>
            {step === "where" && (
              <p className="text-sm text-muted-foreground">{t("assign.scope.intro")}</p>
            )}
          </div>
          {step === "who" && (
            <AssigneeStep
              assigneeType={assigneeType}
              onAssigneeTypeChange={setAssigneeType}
              users={users}
              onUsersChange={setUsers}
              offeredGroups={rolesAndGroups.groups}
              groups={groups}
              onGroupsChange={setGroups}
            />
          )}
          {step === "role" && (
            <RoleStep
              roles={roles}
              selectedRole={role}
              onSelectedRoleChange={(chosen) => {
                setRoleId(chosen.id);
                setScope(null);
              }}
              canCreate={canCreate}
              onRoleCreated={(created) => {
                setCreatedRoles((current) => [...current, created]);
                setRoleId(created.id);
                setScope(null);
              }}
            />
          )}
          {step === "where" && (
            <ScopePicker
              scopes={role ? getRoleScopes(role, permissionList.permissions) : []}
              roles={roles}
              groups={rolesAndGroups.groups}
              plugins={pluginsError ? null : plugins}
              value={scope}
              onChange={(chosen) => {
                setScope(chosen);
                assignment.reset();
              }}
            />
          )}
        </section>
      )}
      {step === "done" && role && scope && (
        <AssignedNotice
          role={role}
          assigneeNames={assignees.map(({ name }) => name)}
          scope={scope}
          headingRef={stepHeading}
        />
      )}
      {step === "where" && assignment.error && (
        <Alert severity="error" className="mt-6">
          {assignment.error}
        </Alert>
      )}
      {step !== "done" && (
        <div className="mt-8 flex flex-wrap items-center gap-3 border-t border-border pt-5">
          <Button asChild variant="ghost" size="sm" className="border border-border">
            <Link href={PEOPLE_AND_ACCESS_PATH}>{t("assign.cancel")}</Link>
          </Button>
          {step !== "who" && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                assignment.reset();
                setStep(ASSIGNMENT_STEPS[stepIndex - 1]);
              }}
            >
              {t("assign.back")}
            </Button>
          )}
          {/* Keyed so the Next button is not reused: a double-click on Next must not assign. */}
          {step === "where" ? (
            <Button
              key="assign"
              size="sm"
              className="ml-auto"
              disabled={!isScopeComplete(scope)}
              loading={assignment.isSaving}
              onClick={assignRole}
            >
              {t("assign.title")}
            </Button>
          ) : (
            <Button
              key="next"
              size="sm"
              className="ml-auto"
              disabled={step === "who" ? assignees.length === 0 : role === null}
              onClick={() => setStep(ASSIGNMENT_STEPS[stepIndex + 1])}
            >
              {t("assign.next")}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
