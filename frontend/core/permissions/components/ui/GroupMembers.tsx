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
import { usePagedList, type PagedListState } from "@/core/permissions/hooks";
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
 * Moves focus to the element the ref is on. Outside the component, so React calls it only when an
 * element becomes the target.
 */
function focusElement(element: HTMLElement | null) {
  element?.focus();
}

/** One member as a table row, with a button to remove them when allowed. */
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

/** The group's members as a table, with a Remove button on each row when allowed. */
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

/** Says how many of the group's members show, with Show more when more remain. */
function GroupMembersFooter({
  list,
  memberCount,
  isFocused,
  onShowMore,
}: {
  list: Extract<PagedListState<GroupMemberResponse>, { status: "loaded" }>;
  memberCount: number;
  isFocused: boolean;
  onShowMore: () => void;
}) {
  const t = useTranslations("permissions.groups.members");
  const tList = useTranslations("permissions.list");
  return (
    <>
      {list.more === "failed" && <Alert severity="error">{tList("moreFailed")}</Alert>}
      {(list.entries.length > 0 || list.hasNextPage) && (
        <div className="flex items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">
            {t("showing", { shown: list.entries.length, total: memberCount })}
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

/**
 * Asks before removing `member` from the group, warning when that is the signed-in user, and says so
 * if removing fails.
 */
function RemoveMemberDialog({
  member,
  groupName,
  onConfirm,
  onClose,
}: {
  member: GroupMemberResponse;
  groupName: string;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}) {
  const t = useTranslations("permissions.groups.members.remove");
  const tForm = useTranslations("permissions.form");
  const { user } = useAuth();
  return (
    <ConfirmDialog
      title={t("title", { name: member.name, group: groupName })}
      description={
        <>
          {t("description", { name: member.name })}
          {member.user_id === user?.id && <strong className="mt-2 block">{t("ownAccess")}</strong>}
        </>
      }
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
 * A group's members, oldest first, with Show more for the rest. Loads them a page at a time and,
 * when allowed, removes a member after asking.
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
  const { token } = useAuth();
  const loadMembers = useCallback(
    (activeToken: string, page: GroupMemberPageQuery) =>
      listGroupMembers(activeToken, groupId, page),
    [groupId],
  );
  const { list, loadMore, remove } = usePagedList(token, loadMembers, GROUP_MEMBERS_PAGE_SIZE);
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
