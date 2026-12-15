"use client";

import { useCallback, useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Avatar } from "@/core/components/ui/Avatar";
import { Button } from "@/core/components/ui/Button";
import { Spinner } from "@/core/components/ui/Spinner";
import { listGroupMembers, type GroupMemberPageQuery } from "@/core/permissions/client";
import { usePagedList } from "@/core/permissions/hooks";

/** How many members the list shows before offering more. */
export const GROUP_MEMBERS_PAGE_SIZE = 50;

/** Focuses the row given this ref. At module level so React calls it once per row, not per render. */
function focusRow(row: HTMLTableRowElement | null) {
  row?.focus();
}

/**
 * A table of the members of the group `groupId`, oldest first: who, and since when. Loads a page
 * at a time, saying how many of the group's `memberCount` members it shows.
 */
export function GroupMembers({ groupId, memberCount }: { groupId: number; memberCount: number }) {
  const t = useTranslations("permissions.groups.members");
  const format = useFormatter();
  const { token } = useAuth();
  const loadMembers = useCallback(
    (activeToken: string, page: GroupMemberPageQuery) =>
      listGroupMembers(activeToken, groupId, page),
    [groupId],
  );
  const { list, loadMore } = usePagedList(token, loadMembers, GROUP_MEMBERS_PAGE_SIZE);
  // The first member "Show more" added; its row takes focus.
  const [focusedMemberId, setFocusedMemberId] = useState<number>();

  if (list.status === "failed") return <Alert severity="error">{t("loadFailed")}</Alert>;
  if (list.status !== "loaded") {
    return (
      <div role="status" aria-label={t("loading")} className="flex justify-center py-8">
        <Spinner size="md" />
      </div>
    );
  }
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">{t("intro")}</p>
      {list.entries.length === 0 ? (
        <p className="rounded-lg border border-border bg-card p-12 text-center text-muted-foreground">
          {t("empty")}
        </p>
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border border-border bg-card">
            <table aria-label={t("label")} className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-border bg-surface-variant/50 text-muted-foreground">
                  <th scope="col" className="px-4 py-3 font-medium">
                    {t("columns.member")}
                  </th>
                  <th scope="col" className="w-48 px-4 py-3 font-medium">
                    {t("columns.since")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {list.entries.map((member) => (
                  <tr
                    key={member.user_id}
                    ref={member.user_id === focusedMemberId ? focusRow : undefined}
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
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {list.more === "failed" && <Alert severity="error">{t("moreFailed")}</Alert>}
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm text-muted-foreground">
              {t("showing", { shown: list.entries.length, total: memberCount })}
            </p>
            {list.hasNextPage && (
              <Button
                variant="outline"
                size="sm"
                loading={list.more === "loading"}
                onClick={async () => setFocusedMemberId((await loadMore())?.user_id)}
              >
                {t("more")}
              </Button>
            )}
          </div>
        </>
      )}
    </div>
  );
}
