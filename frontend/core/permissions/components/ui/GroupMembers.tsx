"use client";

import { useCallback, useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { SectionSpinner } from "@/core/components/ui/Spinner";
import {
  listGroupMembers,
  removeGroupMember,
  type GroupMemberPageQuery,
} from "@/core/permissions/client";
import {
  focusElement,
  GroupMembersFooter,
  GroupMembersTable,
} from "@/core/permissions/components/ui/GroupMembersTable";
import { RemoveMemberDialog } from "@/core/permissions/components/ui/RemoveMemberDialog";
import { usePagedList } from "@/core/permissions/hooks";
import type { GroupMemberResponse } from "@/core/permissions/types";

/** How many members the list shows before offering more. */
export const GROUP_MEMBERS_PAGE_SIZE = 50;

/** Focus target for the message shown when the group has no members. */
const EMPTY_MESSAGE = "empty";

/** Focus target for the Show more button. */
const SHOW_MORE = "more";

/** Where focus goes next: a member's row by user id, the no-members message or Show more. */
type FocusTarget = number | typeof EMPTY_MESSAGE | typeof SHOW_MORE;

/**
 * A group's members, oldest first, with Show more for the rest. Loads them a page at a time, again
 * when `reloadKey` changes, and, when allowed, removes a member after asking.
 */
export function GroupMembers({
  groupId,
  groupName,
  memberCount,
  canRemove,
  onRemoved,
  reloadKey,
}: {
  groupId: number;
  groupName: string;
  memberCount: number;
  canRemove: boolean;
  onRemoved: () => void;
  /** Changing it loads the members again, after the caller has changed them. */
  reloadKey?: number;
}) {
  const t = useTranslations("permissions.groups.members");
  const { token } = useAuth();
  const loadMembers = useCallback(
    (activeToken: string, page: GroupMemberPageQuery) =>
      listGroupMembers(activeToken, groupId, page),
    [groupId],
  );
  const { list, loadMore, remove } = usePagedList(
    token,
    loadMembers,
    GROUP_MEMBERS_PAGE_SIZE,
    reloadKey,
  );
  const [focusTarget, setFocusTarget] = useState<FocusTarget>();
  const [removing, setRemoving] = useState<GroupMemberResponse | null>(null);

  // Clear the target once it has focus, so the same row can be focused again later.
  useEffect(() => {
    if (focusTarget !== undefined) setFocusTarget(undefined);
  }, [focusTarget]);

  if (list.status === "failed") return <Alert severity="error">{t("loadFailed")}</Alert>;
  if (list.status !== "loaded") {
    return <SectionSpinner label={t("loading")} />;
  }

  const confirmRemove = async (member: GroupMemberResponse) => {
    if (!token) throw new Error("not signed in");
    await removeGroupMember(token, groupId, member.user_id);
    const index = list.entries.indexOf(member);
    const neighbour = list.entries[index + 1] ?? list.entries[index - 1];
    remove(member);
    setRemoving(null);
    setFocusTarget(neighbour?.user_id ?? (list.hasNextPage ? SHOW_MORE : EMPTY_MESSAGE));
    onRemoved();
  };

  return (
    <div className="space-y-4">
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
        <GroupMembersTable
          members={list.entries}
          groupName={groupName}
          focusedUserId={typeof focusTarget === "number" ? focusTarget : undefined}
          onRemove={canRemove ? setRemoving : undefined}
        />
      )}
      <GroupMembersFooter
        list={list}
        memberCount={memberCount}
        isFocused={focusTarget === SHOW_MORE}
        onShowMore={async () => setFocusTarget((await loadMore())?.user_id)}
      />
      {removing && (
        <RemoveMemberDialog
          member={removing}
          groupName={groupName}
          onConfirm={() => confirmRemove(removing)}
          onClose={() => setRemoving(null)}
        />
      )}
    </div>
  );
}
