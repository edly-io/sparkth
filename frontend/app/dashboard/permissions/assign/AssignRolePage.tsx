"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Forbidden } from "@/core/components/layout/Forbidden";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { Spinner } from "@/core/components/ui/Spinner";
import { PermissionsBreadcrumb } from "@/core/permissions/components/layout/PermissionsBreadcrumb";
import { ScopePicker } from "@/core/permissions/components/ui/ScopePicker";
import { useIdParam, usePermissionList, useRoleAccess } from "@/core/permissions/hooks";
import { ASSIGNMENT_STEPS } from "@/core/permissions/constants";
import { getRolePath, PEOPLE_AND_ACCESS_PATH } from "@/core/permissions/paths";
import { getRoleScopes } from "@/core/permissions/permissionList";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import { isScopeComplete } from "@/core/permissions/scopes";
import { ASSIGN_ROLE_CHECKS } from "@/core/permissions/section";
import type {
  AssignedSummary,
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

/** The message for each way assigning can fail, apart from the API's own reason. */
const SUBMIT_ERRORS = {
  failed: "assign.submitFailed",
  notFound: "assign.submitNotFound",
  refused: "assign.submitRefused",
} as const;

/**
 * The page that gives a role. One step picks the users or groups, the next picks the role, and the
 * last picks where it applies and assigns it.
 * Shows the no-access page to anyone without the permissions it needs.
 */
export default function AssignRolePage() {
  const t = useTranslations("permissions");
  // The role the link asks for, if any.
  const linkedRoleId = useIdParam("role");
  const format = useFormatter();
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
  // The role is kept by id and looked up among the offered roles, so one named by the link is chosen
  // once they load.
  const [roleId, setRoleId] = useState<number | null>(linkedRoleId);
  const [scope, setScope] = useState<Scope | null>(null);
  const [createdRoles, setCreatedRoles] = useState<RoleResponse[]>([]);
  const [assigned, setAssigned] = useState<AssignedSummary | null>(null);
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
  const linkedRole =
    roles.find((offered) => offered.id === linkedRoleId && !offered.is_default) ?? null;
  // Where Cancel and the Done link lead: the role's page when the link named a role, otherwise
  // People & access.
  const returnTo = linkedRole
    ? {
        href: getRolePath(linkedRole.id),
        label: t("assign.done.backToRole", { role: formatRoleName(linkedRole.name) }),
      }
    : { href: PEOPLE_AND_ACCESS_PATH, label: t("assign.done.back") };
  const assignees = assigneeType === "users" ? users : groups;
  const stepIndex = ASSIGNMENT_STEPS.indexOf(step);
  const stepHeadings: Record<Exclude<AssignmentStep, "done">, string> = {
    who: t("assign.assignee.heading"),
    role: t("assign.role.heading"),
    where: t("assign.steps.where"),
  };
  let submitError: string | null = null;
  if (assignment.status === "invalid") {
    submitError = assignment.invalidReason;
  } else if (assignment.status !== "idle" && assignment.status !== "saving") {
    submitError = t(SUBMIT_ERRORS[assignment.status]);
  }

  const submit = async () => {
    // The button is only enabled with a role and a complete scope.
    if (!role || !isScopeComplete(scope)) throw new Error("nothing to assign yet");
    const ids = assignees.map(({ id }) => id);
    if (await assignment.assign(role.id, assigneeType, ids, scope)) {
      setAssigned({
        role: formatRoleName(role.name),
        assignees: format.list(assignees.map(({ name }) => name)),
        scope: scope.name,
        scopeObject: scope.object?.name ?? "",
      });
      setStep("done");
    }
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
          {step === "role" && linkedRoleId !== null && !linkedRole && (
            <p className="max-w-xl text-sm text-muted-foreground">
              {t("assign.role.linkedRoleUnavailable")}
            </p>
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
      {step === "done" && assigned && (
        <AssignedNotice assigned={assigned} headingRef={stepHeading} returnTo={returnTo} />
      )}
      {step === "where" && submitError && (
        <Alert severity="error" className="mt-6">
          {submitError}
        </Alert>
      )}
      {step !== "done" && (
        <div className="mt-8 flex flex-wrap items-center gap-3 border-t border-border pt-5">
          <Button asChild variant="ghost" size="sm" className="border border-border">
            <Link href={returnTo.href}>{t("assign.cancel")}</Link>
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
          {step === "where" ? (
            <Button
              key="assign"
              size="sm"
              className="ml-auto"
              disabled={!isScopeComplete(scope)}
              loading={assignment.status === "saving"}
              onClick={submit}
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
