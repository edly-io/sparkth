"use client";

import { useCallback, useState } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { SectionSpinner } from "@/core/components/ui/Spinner";
import {
  listGroupRoles,
  revokeGroupRoleAssignment,
  type GroupRolePageQuery,
} from "@/core/permissions/client";
import { ListFooter, ListTable, SinceCell } from "@/core/permissions/components/ui/ListTable";
import { RevokeRoleDialog } from "@/core/permissions/components/ui/RevokeRoleDialog";
import { useFocusOnShow, usePagedList, useScopeLabel } from "@/core/permissions/hooks";
import { getRolePath } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import { getStoredScope } from "@/core/permissions/scopes";
import type { GroupRoleAssignmentResponse } from "@/core/permissions/types";
import { ApiRequestError } from "@/lib/api";

/** How many roles the list shows before offering more. */
export const GROUP_ROLES_PAGE_SIZE = 50;

/** The key the message shown when the group has no roles takes focus under. */
const EMPTY_KEY = "empty";

/** The key Show more takes focus under. */
const SHOW_MORE_KEY = "more";

/** A role the group holds as table cells: the role, linking to it, where it applies and since when. */
function GroupRoleCells({ groupRole }: { groupRole: GroupRoleAssignmentResponse }) {
  const getScopeLabel = useScopeLabel();
  return (
    <>
      <td className="px-4 py-3">
        <Link
          href={getRolePath(groupRole.role_id)}
          className="text-base font-medium text-foreground hover:underline"
        >
          {formatRoleName(groupRole.role_name)}
        </Link>
      </td>
      <td className="px-4 py-3">
        <p className="font-medium text-foreground">{getScopeLabel(groupRole.scope)}</p>
        <code className="break-all text-xs text-muted-foreground">
          {getStoredScope(groupRole.scope, groupRole.scope_object_id)}
        </code>
      </td>
      <SinceCell date={groupRole.assigned_at} />
    </>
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
  const tList = useTranslations("permissions.list");
  const { token } = useAuth();
  const loadRoles = useCallback(
    (activeToken: string, page: GroupRolePageQuery) => listGroupRoles(activeToken, groupId, page),
    [groupId],
  );
  const { list, loadMore, remove } = usePagedList(token, loadRoles, GROUP_ROLES_PAGE_SIZE);
  // Focus goes to the first row "Show more" added, or to what is beside a row just revoked.
  const { getRef, focus } = useFocusOnShow();
  const [revoking, setRevoking] = useState<GroupRoleAssignmentResponse | null>(null);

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
    if (neighbour) focus(String(neighbour.id));
    else focus(list.hasNextPage ? SHOW_MORE_KEY : EMPTY_KEY);
    onRevoked();
  };

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">{t("intro")}</p>
      {list.entries.length === 0 && !list.hasNextPage && (
        <p
          ref={getRef(EMPTY_KEY)}
          tabIndex={-1}
          className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground"
        >
          {t("empty")}
        </p>
      )}
      {list.entries.length > 0 && (
        <ListTable
          label={t("label")}
          columns={[
            { label: t("columns.role") },
            { label: t("columns.where") },
            { label: tList("since"), className: "w-48" },
          ]}
          entries={list.entries}
          getKey={(groupRole) => String(groupRole.id)}
          getRowRef={getRef}
          renderCells={(groupRole) => <GroupRoleCells groupRole={groupRole} />}
          action={
            canRevoke
              ? {
                  header: t("columns.actions"),
                  button: t("revoke.button"),
                  getLabel: (groupRole) =>
                    t("revoke.label", {
                      role: formatRoleName(groupRole.role_name),
                      group: groupRole.group_name,
                    }),
                  onClick: setRevoking,
                }
              : undefined
          }
        />
      )}
      {(list.entries.length > 0 || list.hasNextPage) && (
        <ListFooter
          summary={t("showing", { shown: list.entries.length, total: roleCount })}
          list={list}
          onShowMore={async () => {
            const firstAdded = await loadMore();
            if (firstAdded) focus(String(firstAdded.id));
          }}
          showMoreRef={getRef(SHOW_MORE_KEY)}
        />
      )}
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
