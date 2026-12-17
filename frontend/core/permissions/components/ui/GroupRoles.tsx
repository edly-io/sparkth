"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Button } from "@/core/components/ui/Button";
import { ConfirmDialog } from "@/core/components/ui/ConfirmDialog";
import { SectionSpinner } from "@/core/components/ui/Spinner";
import {
  listGroupRoles,
  revokeGroupRoleAssignment,
  type GroupRolePageQuery,
} from "@/core/permissions/client";
import { usePagedList, useScopeLabel, type PagedListState } from "@/core/permissions/hooks";
import { getRolePath } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import { getStoredScope } from "@/core/permissions/scopes";
import type { GroupRoleAssignmentResponse } from "@/core/permissions/types";
import { ApiRequestError } from "@/lib/api";

/** How many roles the list shows before offering more. */
export const GROUP_ROLES_PAGE_SIZE = 50;

/** Focus target for the message shown when the group has no roles. */
const EMPTY_MESSAGE = "empty";

/** Focus target for the Show more button. */
const SHOW_MORE = "more";

/** Where focus goes next: a role's row by assignment id, the no-roles message or Show more. */
type FocusTarget = number | typeof EMPTY_MESSAGE | typeof SHOW_MORE;

/**
 * Moves focus to the element the ref is on. Outside the component, so React calls it only when an
 * element becomes the target.
 */
function focusElement(element: HTMLElement | null) {
  element?.focus();
}

/** One role the group holds as a table row, with a button to revoke it when allowed. */
function GroupRoleRow({
  groupRole,
  isFocused,
  onRevoke,
}: {
  groupRole: GroupRoleAssignmentResponse;
  isFocused: boolean;
  onRevoke?: () => void;
}) {
  const t = useTranslations("permissions.groups.roles");
  const format = useFormatter();
  const getScopeLabel = useScopeLabel();
  const name = formatRoleName(groupRole.role_name);
  return (
    <tr
      ref={isFocused ? focusElement : undefined}
      tabIndex={-1}
      className="border-b border-border last:border-b-0"
    >
      <td className="px-4 py-3">
        <Link
          href={getRolePath(groupRole.role_id)}
          className="text-base font-medium text-foreground hover:underline"
        >
          {name}
        </Link>
      </td>
      <td className="px-4 py-3">
        <p className="font-medium text-foreground">{getScopeLabel(groupRole.scope)}</p>
        <code className="break-all text-xs text-muted-foreground">
          {getStoredScope(groupRole.scope, groupRole.scope_object_id)}
        </code>
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">
        {format.dateTime(new Date(groupRole.assigned_at), { dateStyle: "medium" })}
      </td>
      {onRevoke && (
        <td className="px-4 py-3 text-right">
          <Button
            variant="outline-error"
            size="sm"
            className="px-2.5 py-1 text-xs"
            aria-label={t("revoke.label", { role: name, group: groupRole.group_name })}
            onClick={onRevoke}
          >
            {t("revoke.button")}
          </Button>
        </td>
      )}
    </tr>
  );
}

/** The group's roles as a table, with a Revoke button on each row when allowed. */
function GroupRolesTable({
  groupRoles,
  focusTarget,
  onRevoke,
}: {
  groupRoles: GroupRoleAssignmentResponse[];
  focusTarget?: FocusTarget;
  onRevoke?: (groupRole: GroupRoleAssignmentResponse) => void;
}) {
  const t = useTranslations("permissions.groups.roles");
  const tList = useTranslations("permissions.list");
  return (
    <div className="overflow-x-auto rounded-lg border border-border bg-card">
      <table aria-label={t("label")} className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-border bg-surface-variant/50 text-muted-foreground">
            <th scope="col" className="px-4 py-3 font-medium">
              {t("columns.role")}
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              {t("columns.where")}
            </th>
            <th scope="col" className="w-48 px-4 py-3 font-medium">
              {tList("since")}
            </th>
            {onRevoke && (
              <th scope="col" className="px-4 py-3">
                <span className="sr-only">{t("columns.actions")}</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {groupRoles.map((groupRole) => (
            <GroupRoleRow
              key={groupRole.id}
              groupRole={groupRole}
              isFocused={groupRole.id === focusTarget}
              onRevoke={onRevoke && (() => onRevoke(groupRole))}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Says how many of the group's roles show, with Show more when more remain. */
function GroupRolesFooter({
  list,
  roleCount,
  isFocused,
  onShowMore,
}: {
  list: Extract<PagedListState<GroupRoleAssignmentResponse>, { status: "loaded" }>;
  roleCount: number;
  isFocused: boolean;
  onShowMore: () => void;
}) {
  const t = useTranslations("permissions.groups.roles");
  const tList = useTranslations("permissions.list");
  return (
    <>
      {list.more === "failed" && <Alert severity="error">{tList("moreFailed")}</Alert>}
      {(list.entries.length > 0 || list.hasNextPage) && (
        <div className="flex items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">
            {t("showing", { shown: list.entries.length, total: roleCount })}
          </p>
          {list.hasNextPage && (
            <Button
              ref={isFocused ? focusElement : undefined}
              variant="outline"
              size="sm"
              loading={list.more === "loading"}
              onClick={onShowMore}
            >
              {tList("more")}
            </Button>
          )}
        </div>
      )}
    </>
  );
}

/** Asks before revoking `groupRole` from the group, and says so if revoking fails. */
function RevokeRoleDialog({
  groupRole,
  onConfirm,
  onClose,
}: {
  groupRole: GroupRoleAssignmentResponse;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}) {
  const t = useTranslations("permissions.groups.roles.revoke");
  const tForm = useTranslations("permissions.form");
  const getScopeLabel = useScopeLabel();
  const names = { role: formatRoleName(groupRole.role_name), group: groupRole.group_name };
  return (
    <ConfirmDialog
      title={t("title", names)}
      description={t("description", { ...names, where: getScopeLabel(groupRole.scope) })}
      confirmLabel={t("confirm")}
      pendingLabel={t("pending")}
      cancelLabel={tForm("cancel")}
      errorMessage={t("failed")}
      onConfirm={onConfirm}
      onClose={onClose}
    />
  );
}

/**
 * The roles a group holds, oldest first, with Show more for the rest. Loads them a page at a time
 * and, when allowed, revokes a role from the group after asking.
 */
export function GroupRoles({
  groupId,
  roleCount,
  canRevoke,
  onRevoked,
}: {
  groupId: number;
  roleCount: number;
  canRevoke: boolean;
  onRevoked: () => void;
}) {
  const t = useTranslations("permissions.groups.roles");
  const { token } = useAuth();
  const loadRoles = useCallback(
    (activeToken: string, page: GroupRolePageQuery) => listGroupRoles(activeToken, groupId, page),
    [groupId],
  );
  const { list, loadMore, remove } = usePagedList(token, loadRoles, GROUP_ROLES_PAGE_SIZE);
  const [focusTarget, setFocusTarget] = useState<FocusTarget>();
  const [revoking, setRevoking] = useState<GroupRoleAssignmentResponse | null>(null);

  // Clear the target once it has focus, so the same row can be focused again later.
  useEffect(() => {
    if (focusTarget !== undefined) setFocusTarget(undefined);
  }, [focusTarget]);

  if (list.status === "failed") return <Alert severity="error">{t("loadFailed")}</Alert>;
  if (list.status !== "loaded") return <SectionSpinner label={t("loading")} />;

  const confirmRevoke = async (groupRole: GroupRoleAssignmentResponse) => {
    if (!token) throw new Error("not signed in");
    try {
      await revokeGroupRoleAssignment(token, groupRole.role_id, groupRole.id);
    } catch (error) {
      // Someone else already revoked it: the row goes all the same.
      if (!(error instanceof ApiRequestError && error.status === 404)) throw error;
    }
    const index = list.entries.indexOf(groupRole);
    const neighbour = list.entries[index + 1] ?? list.entries[index - 1];
    remove(groupRole);
    setRevoking(null);
    setFocusTarget(neighbour?.id ?? (list.hasNextPage ? SHOW_MORE : EMPTY_MESSAGE));
    onRevoked();
  };

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">{t("intro")}</p>
      {list.entries.length === 0 && !list.hasNextPage && (
        <p
          ref={focusTarget === EMPTY_MESSAGE ? focusElement : undefined}
          tabIndex={-1}
          className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground"
        >
          {t("empty")}
        </p>
      )}
      {list.entries.length > 0 && (
        <GroupRolesTable
          groupRoles={list.entries}
          focusTarget={focusTarget}
          onRevoke={canRevoke ? setRevoking : undefined}
        />
      )}
      <GroupRolesFooter
        list={list}
        roleCount={roleCount}
        isFocused={focusTarget === SHOW_MORE}
        onShowMore={async () => setFocusTarget((await loadMore())?.id)}
      />
      {revoking && (
        <RevokeRoleDialog
          groupRole={revoking}
          onConfirm={() => confirmRevoke(revoking)}
          onClose={() => setRevoking(null)}
        />
      )}
    </div>
  );
}
