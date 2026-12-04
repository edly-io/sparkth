"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Check } from "lucide-react";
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
import { UserPicker, type ChosenUser } from "@/core/permissions/components/ui/UserPicker";
import { useRoleAccess } from "@/core/permissions/hooks";
import { MAX_ASSIGNEES, MIN_USER_SEARCH_LENGTH } from "@/core/permissions/constants";
import { isScopeComplete } from "@/core/permissions/scopes";
import { getRolePath, PEOPLE_PATH } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import { ASSIGN_ROLE_CHECKS } from "@/core/permissions/section";
import type {
  GroupResponse,
  RoleCreate,
  RoleResponse,
  ScopeChoice,
} from "@/core/permissions/types";
import { usePluginContext } from "@/core/plugins/context";
import { usePermissionChecks } from "@/lib/permissions/hooks";
import { useAssignRole, useRolesAndGroups, type AssignTo } from "./hooks";

/** The steps of giving a role, in order. */
const STEPS = ["assignee", "scope", "done"] as const;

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
  const pluginList = usePluginContext();
  const [step, setStep] = useState<(typeof STEPS)[number]>("assignee");
  const [assignTo, setAssignTo] = useState<AssignTo>("users");
  const [users, setUsers] = useState<ChosenUser[]>([]);
  const [groups, setGroups] = useState<GroupResponse[]>([]);
  // The role is kept by id, so one named by the link is chosen once the roles have loaded.
  const [roleId, setRoleId] = useState<number | null>(linkedRoleId);
  const [scope, setScope] = useState<ScopeChoice | null>(null);
  const [creatingRole, setCreatingRole] = useState(false);
  const [createdRoles, setCreatedRoles] = useState<RoleResponse[]>([]);
  // What was assigned, kept as the Done step says it.
  const [assigned, setAssigned] = useState<{
    role: string;
    assignees: string;
    scope: string;
    name: string;
  } | null>(null);
  const stepHeading = useRef<HTMLHeadingElement>(null);
  const isFirstStep = useRef(true);

  // The button that changed the step is gone, so focus moves to the new step's heading.
  useEffect(() => {
    if (isFirstStep.current) {
      isFirstStep.current = false;
      return;
    }
    stepHeading.current?.focus();
  }, [step]);

  if (access.includes("denied")) return <Forbidden />;
  if (rolesAndGroups.status === "failed" || pluginList.error) {
    return <Alert severity="error">{t("assign.loadFailed")}</Alert>;
  }
  if (rolesAndGroups.status !== "loaded" || pluginList.loading || access.includes("checking")) {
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

  const submit = async () => {
    // The button is only enabled with a role and a complete scope.
    if (!role || !isScopeComplete(scope)) throw new Error("nothing to assign yet");
    const ids = assignees.map(({ id }) => id);
    if (await assignment.assign(role.id, assignTo, ids, scope)) {
      setAssigned({
        role: formatRoleName(role.name),
        assignees: format.list(assignees.map(({ name }) => name)),
        scope: scope.scope,
        name: scope.object?.name ?? "",
      });
      setStep("done");
    }
  };

  const create = async (newRole: RoleCreate) => {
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
      <ol
        aria-label={t("assign.steps.label")}
        className="mt-7 flex flex-wrap gap-3 rounded-xl border border-border bg-surface-variant/40 px-4 py-2.5 text-sm"
      >
        {STEPS.map((name, index) => {
          const isCurrent = name === step;
          const isFinished = index < STEPS.indexOf(step);
          return (
            <li
              key={name}
              aria-current={isCurrent ? "step" : undefined}
              className={twMerge(
                "flex flex-1 basis-44 items-center gap-2 font-medium text-muted-foreground",
                isCurrent && "font-semibold text-foreground",
              )}
            >
              <span
                className={twMerge(
                  "flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-border bg-card text-xs font-bold",
                  isCurrent && "border-foreground bg-foreground text-background",
                  isFinished && "border-primary-600 bg-primary-600 text-white",
                )}
              >
                {isFinished ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : index + 1}
              </span>
              {t(`assign.steps.${name}`)}
              {isFinished && <span className="sr-only"> {t("assign.steps.finished")}</span>}
            </li>
          );
        })}
      </ol>

      {step === "assignee" && (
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
              aria-label={t("assign.assignee.heading")}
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
                hint={t("assign.users.hint", { min: MIN_USER_SEARCH_LENGTH, max: MAX_ASSIGNEES })}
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
            onCreate={create}
            onClose={() => setCreatingRole(false)}
          />
        </>
      )}

      {step === "scope" && (
        <section aria-labelledby="assign-scope" className="mt-7 space-y-4">
          <div className="space-y-1">
            <h2
              id="assign-scope"
              ref={stepHeading}
              tabIndex={-1}
              className="text-lg font-semibold text-foreground outline-none"
            >
              {t("assign.steps.scope")}
            </h2>
            <p className="text-sm text-muted-foreground">{t("assign.scope.intro")}</p>
          </div>
          <ScopePicker
            roles={roles}
            groups={rolesAndGroups.groups}
            plugins={pluginList.plugins}
            value={scope}
            onChange={(choice) => {
              setScope(choice);
              assignment.reset();
            }}
          />
        </section>
      )}

      {step === "done" && assigned && (
        <div className="mt-7 flex gap-3 rounded-xl border border-success-100 bg-success-50 px-4 py-4 dark:border-success-700/40 dark:bg-success-700/15">
          <Check className="mt-0.5 h-5 w-5 shrink-0 text-success-700" aria-hidden="true" />
          <div className="space-y-1">
            <h2
              ref={stepHeading}
              tabIndex={-1}
              className="font-semibold text-foreground outline-none"
            >
              {t("assign.done.title", assigned)}
            </h2>
            <p className="text-sm text-muted-foreground">{t("assign.done.note")}</p>
            <Link
              href={returnTo.href}
              className="inline-block pt-1 text-sm font-semibold text-primary-700 underline hover:text-primary-800"
            >
              {returnTo.label}
            </Link>
          </div>
        </div>
      )}

      {step === "scope" && assignment.status === "failed" && (
        <Alert severity="error" className="mt-6">
          {t("assign.submitFailed")}
        </Alert>
      )}
      {step === "scope" && assignment.status === "outdated" && (
        <Alert severity="error" className="mt-6">
          {t("assign.submitOutdated")}
        </Alert>
      )}
      {step === "scope" && assignment.status === "refused" && (
        <Alert severity="error" className="mt-6">
          {t("assign.submitRefused")}
        </Alert>
      )}
      {step !== "done" && (
        <div className="mt-8 flex flex-wrap items-center gap-3 border-t border-border pt-5">
          <Button asChild variant="ghost" size="sm" className="border border-border">
            <Link href={returnTo.href}>{t("assign.cancel")}</Link>
          </Button>
          {step === "assignee" ? (
            <Button
              key="next"
              size="sm"
              className="ml-auto"
              disabled={assignees.length === 0 || role === null}
              onClick={() => setStep("scope")}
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
                  setStep("assignee");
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
