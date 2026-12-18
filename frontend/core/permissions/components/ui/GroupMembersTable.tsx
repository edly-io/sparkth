"use client";

import { useFormatter, useTranslations } from "next-intl";
import { Alert } from "@/core/components/ui/Alert";
import { Avatar } from "@/core/components/ui/Avatar";
import { Button } from "@/core/components/ui/Button";
import type { PagedListState } from "@/core/permissions/hooks";
import type { GroupMemberResponse } from "@/core/permissions/types";

/**
 * Moves focus to the element the ref is on. Outside the component, so React calls it only when an
 * element becomes the target.
 */
export function focusElement(element: HTMLElement | null) {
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
export function GroupMembersTable({
  members,
  groupName,
  focusedUserId,
  onRemove,
}: {
  members: GroupMemberResponse[];
  groupName: string;
  /** The member whose row takes focus. */
  focusedUserId?: number;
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
              isFocused={member.user_id === focusedUserId}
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
export function GroupMembersFooter({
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
