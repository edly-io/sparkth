"use client";

import { useCallback, useEffect, useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Avatar } from "@/core/components/ui/Avatar";
import { Button } from "@/core/components/ui/Button";
import { ConfirmDialog } from "@/core/components/ui/ConfirmDialog";
import { SectionSpinner } from "@/core/components/ui/Spinner";
import {
  listGroupMembers,
  removeGroupMember,
  type GroupMemberPageQuery,
} from "@/core/permissions/client";
import { usePagedList } from "@/core/permissions/hooks";
import type { GroupMemberResponse } from "@/core/permissions/types";

/** How many members the list shows before offering more. */
export const GROUP_MEMBERS_PAGE_SIZE = 50;

/** What takes focus once the last member shown is removed: the message saying there are none. */
const EMPTY_MESSAGE = "empty";

/** What takes focus once the last member shown is removed while more remain: the Show more button. */
const SHOW_MORE = "more";

/** What should take focus next: a member's row, by their id, or one of the two above. */
type FocusTarget = number | typeof EMPTY_MESSAGE | typeof SHOW_MORE;

/** Focuses the element given this ref. At module level so React calls it once, not per render. */
function focusElement(element: HTMLElement | null) {
  element?.focus();
}

/** One member's row: who, since when and, with `onRemove`, a button to remove them from the group. */
function GroupMemberRow({
  member,
  groupName,
  isFocused,
  onRemove,
}: {
  member: GroupMemberResponse;
  groupName: string;
  isFocused: boolean;
  onRemove?: () => void;
}) {
  const t = useTranslations("permissions.groups.members");
  const format = useFormatter();
  return (
    <tr
      ref={isFocused ? focusElement : undefined}
      tabIndex={-1}
      className="border-b border-border last:border-b-0"
    >
      <td className="px-4 py-3">
        <div className="flex items-center gap-3">
          <Avatar name={member.name} />
          <div>
            <p className="text-base font-medium text-foreground">{member.name}</p>
            <p className="text-muted-foreground">@{member.username}</p>
          </div>
        </div>
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">
        {format.dateTime(new Date(member.added_at), { dateStyle: "medium" })}
      </td>
      {onRemove && (
        <td className="px-4 py-3 text-right">
          <Button
            variant="outline-error"
            size="sm"
            className="px-2.5 py-1 text-xs"
            aria-label={t("remove.label", { name: member.name, group: groupName })}
            onClick={onRemove}
          >
            {t("remove.button")}
          </Button>
        </td>
      )}
    </tr>
  );
}

/** The table of `members`, the row named by `focusTarget` taking focus; `onRemove` adds the buttons. */
function GroupMembersTable({
  members,
  groupName,
  focusTarget,
  onRemove,
}: {
  members: GroupMemberResponse[];
  groupName: string;
  focusTarget?: FocusTarget;
  onRemove?: (member: GroupMemberResponse) => void;
}) {
  const t = useTranslations("permissions.groups.members");
  const tList = useTranslations("permissions.list");
  return (
    <div className="overflow-x-auto rounded-lg border border-border bg-card">
      <table aria-label={t("label")} className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-border bg-surface-variant/50 text-muted-foreground">
            <th scope="col" className="px-4 py-3 font-medium">
              {t("columns.member")}
            </th>
            <th scope="col" className="w-48 px-4 py-3 font-medium">
              {tList("since")}
            </th>
            {onRemove && (
              <th scope="col" className="px-4 py-3">
                <span className="sr-only">{t("columns.actions")}</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {members.map((member) => (
            <GroupMemberRow
              key={member.user_id}
              member={member}
              isFocused={member.user_id === focusTarget}
              groupName={groupName}
              onRemove={onRemove && (() => onRemove(member))}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * The members of the group `groupId`, oldest first, a page at a time, saying how many of the
 * group's `memberCount` members show. With `canRemove`, each can be removed, after asking, and
 * `onRemoved` is called once they are out.
 */
export function GroupMembers({
  groupId,
  groupName,
  memberCount,
  canRemove,
  onRemoved,
}: {
  groupId: number;
  groupName: string;
  memberCount: number;
  canRemove: boolean;
  onRemoved: () => void;
}) {
  const t = useTranslations("permissions.groups.members");
  const tList = useTranslations("permissions.list");
  const tForm = useTranslations("permissions.form");
  const { token } = useAuth();
  const loadMembers = useCallback(
    (activeToken: string, page: GroupMemberPageQuery) =>
      listGroupMembers(activeToken, groupId, page),
    [groupId],
  );
  const { list, loadMore, remove } = usePagedList(token, loadMembers, GROUP_MEMBERS_PAGE_SIZE);
  // What takes focus next: the first member "Show more" added, or what is beside one just removed.
  const [focusTarget, setFocusTarget] = useState<FocusTarget>();
  const [removing, setRemoving] = useState<GroupMemberResponse | null>(null);

  // Used once: cleared as soon as it has taken focus, so the same target can take it again later.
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
        <GroupMembersTable
          members={list.entries}
          groupName={groupName}
          focusTarget={focusTarget}
          onRemove={canRemove ? setRemoving : undefined}
        />
      )}
      {list.more === "failed" && <Alert severity="error">{tList("moreFailed")}</Alert>}
      {(list.entries.length > 0 || list.hasNextPage) && (
        <div className="flex items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">
            {t("showing", { shown: list.entries.length, total: memberCount })}
          </p>
          {list.hasNextPage && (
            <Button
              ref={focusTarget === SHOW_MORE ? focusElement : undefined}
              variant="outline"
              size="sm"
              loading={list.more === "loading"}
              onClick={async () => setFocusTarget((await loadMore())?.user_id)}
            >
              {tList("more")}
            </Button>
          )}
        </div>
      )}
      {removing && (
        <ConfirmDialog
          title={t("remove.title", { name: removing.name, group: groupName })}
          description={t("remove.description", { name: removing.name })}
          confirmLabel={t("remove.confirm")}
          pendingLabel={t("remove.pending")}
          cancelLabel={tForm("cancel")}
          errorMessage={t("remove.failed")}
          onConfirm={() => confirmRemove(removing)}
          onClose={() => setRemoving(null)}
        />
      )}
    </div>
  );
}
