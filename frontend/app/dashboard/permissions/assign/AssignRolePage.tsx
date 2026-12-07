"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useFormatter, useTranslations } from "next-intl";
import { twMerge } from "tailwind-merge";
import { useAuth } from "@/core/auth/hooks";
import { Forbidden } from "@/core/components/layout/Forbidden";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { Spinner } from "@/core/components/ui/Spinner";
import { createRole } from "@/core/permissions/client";
import { PermissionsBreadcrumb } from "@/core/permissions/components/layout/PermissionsBreadcrumb";
import { CreateRoleDialog } from "@/core/permissions/components/ui/CreateRoleDialog";
import { GroupPicker } from "@/core/permissions/components/ui/GroupPicker";
import { RolePicker } from "@/core/permissions/components/ui/RolePicker";
import { ScopePicker } from "@/core/permissions/components/ui/ScopePicker";
import { UserPicker } from "@/core/permissions/components/ui/UserPicker";
import { useRoleAccess } from "@/core/permissions/hooks";
import { MAX_ASSIGNEES, MIN_SEARCH_QUERY_LENGTH } from "@/core/permissions/constants";
import { isScopeComplete } from "@/core/permissions/scopes";
import { getRolePath, PEOPLE_PATH } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import { ASSIGN_ROLE_CHECKS } from "@/core/permissions/section";
import type {
  AssignedSummary,
  AssignStep,
  AssignTo,
  GroupResponse,
  RoleCreate,
  RoleResponse,
  ScopeChoice,
  SelectedUser,
} from "@/core/permissions/types";
import { usePluginContext } from "@/core/plugins/context";
import { usePermissionChecks } from "@/lib/permissions/hooks";
import { AssignedNotice } from "./AssignedNotice";
import { useAssignRole, useRolesAndGroups } from "./hooks";
import { StepList } from "./StepList";

/** The message for each way assigning can fail. */
const SUBMIT_ERRORS = {
  failed: "assign.submitFailed",
  notFound: "assign.submitNotFound",
  refused: "assign.submitRefused",
} as const;

/**
 * Picks who gets a role, several users or several groups, which role they get, and then where it
 * applies. Shows the no-access page to anyone without the permissions it needs.
 */
export default function AssignRolePage() {
  const t = useTranslations("permissions");
  // The role a link names by id, such as the one from that role's own page.
  const linkedId = Number(useSearchParams()?.get("role"));
  const linkedRoleId = Number.isInteger(linkedId) && linkedId > 0 ? linkedId : null;
  const format = useFormatter();
  const { token } = useAuth();
  const access = usePermissionChecks(token, ASSIGN_ROLE_CHECKS);
  const { canCreate } = useRoleAccess(token);
  const rolesAndGroups = useRolesAndGroups();
  const assignment = useAssignRole();
  const { plugins, loading: pluginsLoading, error: pluginsError } = usePluginContext();
  const [step, setStep] = useState<AssignStep>("whoAndRole");
  const [assignTo, setAssignTo] = useState<AssignTo>("users");
  const [users, setUsers] = useState<SelectedUser[]>([]);
  const [groups, setGroups] = useState<GroupResponse[]>([]);
  // The role is kept by id and looked up among the offered roles, so one named by the link is chosen
  // once they load.
  const [roleId, setRoleId] = useState<number | null>(linkedRoleId);
  const [scope, setScope] = useState<ScopeChoice | null>(null);
  const [creatingRole, setCreatingRole] = useState(false);
  const [createdRoles, setCreatedRoles] = useState<RoleResponse[]>([]);
  const [assigned, setAssigned] = useState<AssignedSummary | null>(null);
  const stepHeading = useRef<HTMLHeadingElement>(null);
  const isFirstRender = useRef(true);

  // The button that changed the step is gone, so focus moves to the new step's heading.
  useEffect(() => {
    if (isFirstRender.current) {
      isFirstRender.current = false;
      return;
    }
    stepHeading.current?.focus();
  }, [step]);

  if (access.includes("denied")) return <Forbidden />;
  if (rolesAndGroups.status === "failed") {
    return <Alert severity="error">{t("assign.loadFailed")}</Alert>;
  }
  if (rolesAndGroups.status !== "loaded" || pluginsLoading || access.includes("checking")) {
    return (
      <div role="status" aria-label={t("assign.loading")} className="flex justify-center py-24">
        <Spinner />
      </div>
    );
  }

  const roles = [...rolesAndGroups.roles, ...createdRoles];
  // The default roles are not offered, since giving them changes nothing.
  const offeredRoles = roles.filter((offered) => !offered.is_default);
  const role = offeredRoles.find((offered) => offered.id === roleId) ?? null;
  const linkedRole = offeredRoles.find((offered) => offered.id === linkedRoleId) ?? null;
  // From a role's page, leaving goes back there.
  const returnTo = linkedRole
    ? {
        href: getRolePath(linkedRole.id),
        label: t("assign.done.backToRole", { role: formatRoleName(linkedRole.name) }),
      }
    : { href: PEOPLE_PATH, label: t("assign.done.back") };
  const defaultRoleNames = roles
    .filter((offered) => offered.is_default)
    .map((offered) => formatRoleName(offered.name));
  const assignees = assignTo === "users" ? users : groups;
  const submitError =
    assignment.status === "idle" || assignment.status === "saving"
      ? null
      : SUBMIT_ERRORS[assignment.status];

  const submit = async () => {
    // The button is only enabled with a role and a complete scope.
    if (!role || !isScopeComplete(scope)) throw new Error("nothing to assign yet");
    const ids = assignees.map(({ id }) => id);
    if (await assignment.assign(role.id, assignTo, ids, scope)) {
      setAssigned({
        role: formatRoleName(role.name),
        assignees: format.list(assignees.map(({ name }) => name)),
        scope: scope.scope,
        scopeObject: scope.object?.name ?? "",
      });
      setStep("done");
    }
  };

  const createAndSelectRole = async (newRole: RoleCreate) => {
    if (!token) throw new Error("not signed in");
    const created = await createRole(token, newRole);
    setCreatedRoles((current) => [...current, created]);
    setRoleId(created.id);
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
        parent={{ href: PEOPLE_PATH, label: t("nav.people") }}
        current={t("assign.title")}
      />
      <header className="mt-3 space-y-2">
        <h1 className="text-2xl font-bold text-foreground sm:text-3xl">{t("assign.title")}</h1>
        <p className="text-sm text-muted-foreground">{t("assign.subtitle")}</p>
      </header>
      <StepList current={step} />

      {step === "whoAndRole" && (
        <>
          <section aria-labelledby="assign-assignee" className="mt-7 space-y-4">
            <h2
              id="assign-assignee"
              ref={stepHeading}
              tabIndex={-1}
              className="text-lg font-semibold text-foreground outline-none"
            >
              {t("assign.assignee.heading")}
            </h2>
            <div
              role="group"
              aria-label={t("assign.assignee.kind")}
              className="inline-flex gap-1 rounded-lg bg-surface-variant p-0.5"
            >
              {(
                [
                  { kind: "users", label: t("assign.assignee.users") },
                  { kind: "groups", label: t("assign.assignee.groups") },
                ] as const
              ).map(({ kind, label }) => (
                <button
                  key={kind}
                  type="button"
                  aria-pressed={assignTo === kind}
                  onClick={() => setAssignTo(kind)}
                  className={twMerge(
                    "min-h-8 rounded-md px-3 text-sm font-medium text-muted-foreground",
                    assignTo === kind
                      ? "bg-card font-semibold text-foreground shadow-sm"
                      : "hover:text-foreground",
                  )}
                >
                  {label}
                </button>
              ))}
            </div>
            {assignTo === "users" ? (
              <UserPicker
                label={t("assign.users.label")}
                hint={t("assign.users.hint", { min: MIN_SEARCH_QUERY_LENGTH, max: MAX_ASSIGNEES })}
                getNoMatches={(search) => t("assign.users.noMatches", { search })}
                multiple
                selected={users}
                onChange={setUsers}
              />
            ) : (
              <div className="space-y-2">
                <GroupPicker
                  groups={rolesAndGroups.groups}
                  selected={groups}
                  onChange={setGroups}
                />
                {rolesAndGroups.groups.length > 0 && (
                  <p className="max-w-xl text-[13px] text-muted-foreground">
                    {t("assign.assignee.groupNote")}
                  </p>
                )}
              </div>
            )}
          </section>
          <section aria-labelledby="assign-role" className="mt-8 space-y-3">
            <h2 id="assign-role" className="text-lg font-semibold text-foreground">
              {t("assign.role.heading")}
            </h2>
            {linkedRoleId !== null && !linkedRole && (
              <p className="max-w-xl text-sm text-muted-foreground">
                {t("assign.role.linkedRoleUnavailable")}
              </p>
            )}
            <RolePicker
              roles={offeredRoles}
              selected={role}
              onChange={(chosen) => setRoleId(chosen.id)}
            />
            <p className="flex max-w-xl flex-wrap gap-x-1 text-[13px] text-muted-foreground">
              {defaultRoleNames.length > 0 && (
                <span>
                  {t("assign.role.defaultRolesNote", {
                    roles: format.list(defaultRoleNames),
                    count: defaultRoleNames.length,
                  })}
                </span>
              )}
              {canCreate && (
                <span>{t.rich("assign.role.createRole", { button: createRoleButton })}</span>
              )}
            </p>
          </section>
          <CreateRoleDialog
            open={creatingRole}
            roles={roles}
            onCreate={createAndSelectRole}
            onClose={() => setCreatingRole(false)}
          />
        </>
      )}

      {step === "where" && (
        <section aria-labelledby="assign-where" className="mt-7 space-y-4">
          <div className="space-y-1">
            <h2
              id="assign-where"
              ref={stepHeading}
              tabIndex={-1}
              className="text-lg font-semibold text-foreground outline-none"
            >
              {t("assign.steps.where")}
            </h2>
            <p className="text-sm text-muted-foreground">{t("assign.scope.intro")}</p>
          </div>
          <ScopePicker
            roles={roles}
            groups={rolesAndGroups.groups}
            plugins={pluginsError ? null : plugins}
            value={scope}
            onChange={(choice) => {
              setScope(choice);
              assignment.reset();
            }}
          />
        </section>
      )}

      {step === "done" && assigned && (
        <AssignedNotice assigned={assigned} headingRef={stepHeading} returnTo={returnTo} />
      )}

      {step === "where" && submitError && (
        <Alert severity="error" className="mt-6">
          {t(submitError)}
        </Alert>
      )}
      {step !== "done" && (
        <div className="mt-8 flex flex-wrap items-center gap-3 border-t border-border pt-5">
          <Button asChild variant="ghost" size="sm" className="border border-border">
            <Link href={returnTo.href}>{t("assign.cancel")}</Link>
          </Button>
          {step === "whoAndRole" ? (
            <Button
              key="next"
              size="sm"
              className="ml-auto"
              disabled={assignees.length === 0 || role === null}
              onClick={() => setStep("where")}
            >
              {t("assign.next")}
            </Button>
          ) : (
            <>
              <Button
                key="back"
                variant="ghost"
                size="sm"
                onClick={() => {
                  assignment.reset();
                  setStep("whoAndRole");
                }}
              >
                {t("assign.back")}
              </Button>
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
            </>
          )}
        </div>
      )}
    </div>
  );
}
