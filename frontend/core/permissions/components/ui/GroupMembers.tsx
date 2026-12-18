"use client";

import { useCallback, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Avatar } from "@/core/components/ui/Avatar";
import { SectionSpinner } from "@/core/components/ui/Spinner";
import {
  listGroupMembers,
  removeGroupMember,
  type GroupMemberPageQuery,
} from "@/core/permissions/client";
import {
  ListFooter,
  ListTable,
  NameCell,
  SinceCell,
} from "@/core/permissions/components/ui/ListTable";
import { RemoveMemberDialog } from "@/core/permissions/components/ui/RemoveMemberDialog";
import { useFocusOnShow, usePagedList } from "@/core/permissions/hooks";
import type { GroupMemberResponse } from "@/core/permissions/types";

/** How many members the list shows before offering more. */
export const GROUP_MEMBERS_PAGE_SIZE = 50;

/** The key the message shown when the group has no members takes focus under. */
const EMPTY_KEY = "empty";

/** The key Show more takes focus under. */
const SHOW_MORE_KEY = "more";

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
  const tList = useTranslations("permissions.list");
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
  // Focus goes to the first row "Show more" added, or to what is beside a row just removed.
  const { getRef, focus } = useFocusOnShow();
  const [removing, setRemoving] = useState<GroupMemberResponse | null>(null);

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
    if (neighbour) focus(String(neighbour.user_id));
    else focus(list.hasNextPage ? SHOW_MORE_KEY : EMPTY_KEY);
    onRemoved();
  };

  return (
    <div className="space-y-4">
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
          columns={[{ label: t("columns.member") }, { label: tList("since"), className: "w-48" }]}
          entries={list.entries}
          getKey={(member) => String(member.user_id)}
          getRowRef={getRef}
          renderCells={(member) => (
            <>
              <NameCell
                avatar={<Avatar name={member.name} />}
                name={member.name}
                detail={`@${member.username}`}
              />
              <SinceCell date={member.added_at} />
            </>
          )}
          action={
            canRemove
              ? {
                  header: t("columns.actions"),
                  button: t("remove.button"),
                  getLabel: (member) => t("remove.label", { name: member.name, group: groupName }),
                  onClick: setRemoving,
                }
              : undefined
          }
        />
      )}
      {(list.entries.length > 0 || list.hasNextPage) && (
        <ListFooter
          summary={t("showing", { shown: list.entries.length, total: memberCount })}
          list={list}
          onShowMore={async () => {
            const firstAdded = await loadMore();
            if (firstAdded) focus(String(firstAdded.user_id));
          }}
          showMoreRef={getRef(SHOW_MORE_KEY)}
        />
      )}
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
