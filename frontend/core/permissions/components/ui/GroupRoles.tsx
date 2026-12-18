"use client";

import { useCallback, useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { SectionSpinner } from "@/core/components/ui/Spinner";
import {
  listGroupRoles,
  revokeGroupRoleAssignment,
  type GroupRolePageQuery,
} from "@/core/permissions/client";
import {
  focusElement,
  GroupRolesFooter,
  GroupRolesTable,
} from "@/core/permissions/components/ui/GroupRolesTable";
import { RevokeRoleDialog } from "@/core/permissions/components/ui/RevokeRoleDialog";
import { usePagedList } from "@/core/permissions/hooks";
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
          focusedId={typeof focusTarget === "number" ? focusTarget : undefined}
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
