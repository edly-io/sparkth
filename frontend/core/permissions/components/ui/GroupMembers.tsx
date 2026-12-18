"use client";

import { useCallback } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Avatar } from "@/core/components/ui/Avatar";
import { SectionSpinner } from "@/core/components/ui/Spinner";
import { listGroupMembers, type GroupMemberPageQuery } from "@/core/permissions/client";
import {
  ListFooter,
  ListTable,
  NameCell,
  SinceCell,
} from "@/core/permissions/components/ui/ListTable";
import { useFocusOnShow, usePagedList } from "@/core/permissions/hooks";

/** How many members the list shows before offering more. */
export const GROUP_MEMBERS_PAGE_SIZE = 50;

/**
 * A table of the members of the group `groupId`, oldest first: who, and since when. Loads a page
 * at a time, saying how many of the group's `memberCount` members it shows.
 */
export function GroupMembers({ groupId, memberCount }: { groupId: number; memberCount: number }) {
  const t = useTranslations("permissions.groups.members");
  const tList = useTranslations("permissions.list");
  const { token } = useAuth();
  const loadMembers = useCallback(
    (activeToken: string, page: GroupMemberPageQuery) =>
      listGroupMembers(activeToken, groupId, page),
    [groupId],
  );
  const { list, loadMore } = usePagedList(token, loadMembers, GROUP_MEMBERS_PAGE_SIZE);
  const { getRef, focus } = useFocusOnShow();

  if (list.status === "failed") return <Alert severity="error">{t("loadFailed")}</Alert>;
  if (list.status !== "loaded") {
    return <SectionSpinner label={t("loading")} />;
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
          />
          <ListFooter
            summary={t("showing", { shown: list.entries.length, total: memberCount })}
            list={list}
            onShowMore={async () => {
              const firstAdded = await loadMore();
              if (firstAdded) focus(String(firstAdded.user_id));
            }}
          />
        </>
      )}
    </div>
  );
}
