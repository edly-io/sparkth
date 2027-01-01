"use client";

import { useCallback, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Avatar } from "@/core/components/ui/Avatar";
import { Button } from "@/core/components/ui/Button";
import { ConfirmDialog } from "@/core/components/ui/ConfirmDialog";
import { SectionSpinner } from "@/core/components/ui/Spinner";
import { GroupAvatar } from "@/core/permissions/components/ui/GroupAvatar";
import { ListTable, NameCell, DateCell } from "@/core/permissions/components/ui/ListTable";
import {
  listRoleGroupAssignments,
  listRoleUserAssignments,
  revokeGroupRoleAssignment,
  revokeUserRoleAssignment,
  type RoleAssignmentPageQuery,
} from "@/core/permissions/client";
import { ApiRequestError } from "@/lib/api";
import { EMPTY_LIST_FOCUS_KEY } from "@/core/permissions/constants";
import { useFocusByKey, usePagedList } from "@/core/permissions/hooks";
import { getStoredScope, isObjectlessScope } from "@/core/permissions/scopes";
import type {
  GroupRoleAssignmentResponse,
  UserRoleAssignmentResponse,
} from "@/core/permissions/types";
import { usePluginContext } from "@/core/plugins/context";
import { displayNameOf } from "@/core/plugins/metadata";

/** How many groups, and how many people, the list shows before offering more. */
export const ASSIGNEES_PAGE_SIZE = 50;

/** One assignee of the role as the list shows it. */
interface Assignee {
  /** Unique in the list: a group's and a person's assignment can share an id. */
  key: string;
  assignmentId: number;
  name: string;
  /** The person's id and username; a group has neither. */
  userId: number | null;
  username: string | null;
  scope: string;
  scopeObjectId: string | null;
  /** Whether a person holds the role over their own records only. */
  appliesToOwnRecords: boolean;
  assignedAt: string;
}

function getGroupAssignee(assignment: GroupRoleAssignmentResponse): Assignee {
  return {
    key: `group-${assignment.id}`,
    assignmentId: assignment.id,
    name: assignment.group_name,
    userId: null,
    username: null,
    scope: assignment.scope,
    scopeObjectId: assignment.scope_object_id,
    appliesToOwnRecords: false,
    assignedAt: assignment.assigned_at,
  };
}

function getPersonAssignee(assignment: UserRoleAssignmentResponse): Assignee {
  return {
    key: `person-${assignment.id}`,
    assignmentId: assignment.id,
    name: assignment.name,
    userId: assignment.user_id,
    username: assignment.username,
    scope: assignment.scope,
    scopeObjectId: assignment.scope_object_id,
    appliesToOwnRecords:
      assignment.scope === "user" && assignment.scope_object_id === String(assignment.user_id),
    assignedAt: assignment.assigned_at,
  };
}

/**
 * A table of the groups, then the people, given a role: who, where it applies and since when.
 *
 * Loads the groups and the people a page at a time and, when allowed, revokes the role from an assignee
 * after asking.
 */
export function RoleAssignees({
  roleId,
  canRevoke,
}: {
  /** The role whose assignees the table lists. */
  roleId: number;
  /** Whether each row offers Revoke. */
  canRevoke: boolean;
}) {
  const t = useTranslations("permissions.roles.detail.assignees");
  const tForm = useTranslations("permissions.form");
  const tList = useTranslations("permissions.list");
  const { token, user } = useAuth();
  const { plugins } = usePluginContext();
  const loadGroups = useCallback(
    async (activeToken: string, page: RoleAssignmentPageQuery) =>
      (await listRoleGroupAssignments(activeToken, roleId, page)).map(getGroupAssignee),
    [roleId],
  );
  const loadPeople = useCallback(
    async (activeToken: string, page: RoleAssignmentPageQuery) =>
      (await listRoleUserAssignments(activeToken, roleId, page)).map(getPersonAssignee),
    [roleId],
  );
  const groups = usePagedList(token, loadGroups, ASSIGNEES_PAGE_SIZE);
  const people = usePagedList(token, loadPeople, ASSIGNEES_PAGE_SIZE);
  const lists = [groups.list, people.list];
  const assignees = lists.flatMap((list) => (list.status === "loaded" ? list.entries : []));
  const { getRef, focus } = useFocusByKey();

  const [revoking, setRevoking] = useState<Assignee | null>(null);

  const confirmRevoke = async (assignee: Assignee) => {
    if (!token) throw new Error("not signed in");
    const isGroup = assignee.username === null;
    const revoke = isGroup ? revokeGroupRoleAssignment : revokeUserRoleAssignment;
    try {
      await revoke(token, roleId, assignee.assignmentId);
    } catch (error) {
      // Someone else already revoked it: the row goes all the same.
      if (!(error instanceof ApiRequestError && error.status === 404)) throw error;
    }
    const index = assignees.indexOf(assignee);
    const neighbour = assignees[index + 1] ?? assignees[index - 1];
    (isGroup ? groups : people).remove(assignee);
    setRevoking(null);
    focus(neighbour ? neighbour.key : EMPTY_LIST_FOCUS_KEY);
  };

  const showMore = async ({ loadMore }: typeof groups) => {
    const firstAdded = await loadMore();
    if (firstAdded) focus(firstAdded.key);
  };

  const formatPlugin = (pluginName: string) => {
    const plugin = plugins.find(({ plugin_name }) => plugin_name === pluginName);
    return plugin ? displayNameOf(plugin) : pluginName;
  };

  const formatWhere = ({ scope, scopeObjectId, appliesToOwnRecords }: Assignee) => {
    if (appliesToOwnRecords) return t("where.own");
    if (scopeObjectId === null) {
      // A scope with no name here, such as one a plugin declares, shows as it is stored.
      return isObjectlessScope(scope) ? t(`where.${scope}`) : scope;
    }
    switch (scope) {
      case "plugin":
        return t("where.plugin", { id: formatPlugin(scopeObjectId) });
      case "group":
      case "user":
      case "role":
        return t(`where.${scope}`, { id: scopeObjectId });
      default:
        return t("where.other", { scope, id: scopeObjectId });
    }
  };

  if (lists.some(({ status }) => status === "loading")) {
    return <SectionSpinner label={t("loading")} />;
  }

  const failed = lists.some(({ status }) => status === "failed");
  const moreFailed = lists.some((list) => list.status === "loaded" && list.more === "failed");
  const hasUnloadedAssignees = lists.some((list) => list.status === "loaded" && list.hasNextPage);

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">{t("intro")}</p>
      {groups.list.status === "failed" && <Alert severity="error">{t("groupsFailed")}</Alert>}
      {people.list.status === "failed" && <Alert severity="error">{t("peopleFailed")}</Alert>}
      {!failed && !hasUnloadedAssignees && assignees.length === 0 && (
        <p
          ref={getRef(EMPTY_LIST_FOCUS_KEY)}
          tabIndex={-1}
          className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground"
        >
          {t("empty")}
        </p>
      )}
      {assignees.length > 0 && (
        <ListTable
          label={t("label")}
          columns={[
            { label: t("columns.assignee") },
            { label: t("columns.where") },
            { label: tList("since") },
          ]}
          entries={assignees}
          getKey={(assignee) => assignee.key}
          getRowRef={getRef}
          renderCells={(assignee) => (
            <>
              <NameCell
                avatar={
                  assignee.username === null ? <GroupAvatar /> : <Avatar name={assignee.name} />
                }
                name={assignee.name}
                detail={assignee.username === null ? t("group") : `@${assignee.username}`}
              />
              <td className="px-4 py-3">
                <p className="font-medium text-foreground">{formatWhere(assignee)}</p>
                {getStoredScope(assignee.scope, assignee.scopeObjectId) !==
                  formatWhere(assignee) && (
                  <code className="text-xs text-muted-foreground">
                    {getStoredScope(assignee.scope, assignee.scopeObjectId)}
                  </code>
                )}
              </td>
              <DateCell date={assignee.assignedAt} />
            </>
          )}
          action={
            canRevoke
              ? {
                  button: t("revoke.button"),
                  getLabel: (assignee) => t("revoke.label", { name: assignee.name }),
                  onClick: setRevoking,
                }
              : undefined
          }
        />
      )}
      {moreFailed && <Alert severity="error">{tList("moreFailed")}</Alert>}
      <div className="flex flex-wrap gap-2">
        {groups.list.status === "loaded" && groups.list.hasNextPage && (
          <Button
            variant="outline"
            size="sm"
            loading={groups.list.more === "loading"}
            onClick={() => showMore(groups)}
          >
            {t("moreGroups")}
          </Button>
        )}
        {people.list.status === "loaded" && people.list.hasNextPage && (
          <Button
            variant="outline"
            size="sm"
            loading={people.list.more === "loading"}
            onClick={() => showMore(people)}
          >
            {t("morePeople")}
          </Button>
        )}
      </div>
      {revoking && (
        <ConfirmDialog
          title={t("revoke.title", { name: revoking.name })}
          description={
            <>
              {t(revoking.username === null ? "revoke.group" : "revoke.person", {
                name: revoking.name,
                where: formatWhere(revoking),
              })}
              {revoking.userId !== null && revoking.userId === user?.id && (
                <strong className="mt-2 block">{t("revoke.ownAccess")}</strong>
              )}
              {revoking.appliesToOwnRecords && (
                <strong className="mt-2 block">
                  {t("revoke.ownRecords", { name: revoking.name })}
                </strong>
              )}
            </>
          }
          confirmLabel={t("revoke.confirm")}
          pendingLabel={t("revoke.pending")}
          cancelLabel={tForm("cancel")}
          errorMessage={t("revoke.failed")}
          onConfirm={() => confirmRevoke(revoking)}
          onClose={() => setRevoking(null)}
        />
      )}
    </div>
  );
}
