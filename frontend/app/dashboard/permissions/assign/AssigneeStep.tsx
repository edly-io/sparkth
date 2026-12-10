"use client";

import { useTranslations } from "next-intl";
import { twMerge } from "tailwind-merge";
import { GroupPicker } from "@/core/permissions/components/ui/GroupPicker";
import { UserPicker } from "@/core/permissions/components/ui/UserPicker";
import { ASSIGNMENT_CANDIDATES, MAX_ASSIGNEES } from "@/core/permissions/constants";
import type { AssignmentCandidate, GroupResponse, SelectedUser } from "@/core/permissions/types";
import { MIN_SEARCH_QUERY_LENGTH } from "@/core/users/constants";

interface AssigneeStepProps {
  candidate: AssignmentCandidate;
  onCandidateChange: (candidate: AssignmentCandidate) => void;
  users: SelectedUser[];
  onUsersChange: (users: SelectedUser[]) => void;
  /** Every group that can be picked. */
  offeredGroups: GroupResponse[];
  groups: GroupResponse[];
  onGroupsChange: (groups: GroupResponse[]) => void;
}

/** The step that picks who gets the role: several users or several groups. */
export function AssigneeStep({
  candidate,
  onCandidateChange,
  users,
  onUsersChange,
  offeredGroups,
  groups,
  onGroupsChange,
}: AssigneeStepProps) {
  const t = useTranslations("permissions.assign");
  return (
    <>
      <div
        role="group"
        aria-label={t("assignee.kind")}
        className="inline-flex gap-1 rounded-lg bg-surface-variant p-0.5"
      >
        {ASSIGNMENT_CANDIDATES.map((kind) => (
          <button
            key={kind}
            type="button"
            aria-pressed={candidate === kind}
            onClick={() => onCandidateChange(kind)}
            className={twMerge(
              "min-h-8 rounded-md px-3 text-sm font-medium text-muted-foreground",
              candidate === kind
                ? "bg-card font-semibold text-foreground shadow-sm"
                : "hover:text-foreground",
            )}
          >
            {t(`assignee.${kind}`)}
          </button>
        ))}
      </div>
      {candidate === "users" ? (
        <UserPicker
          label={t("users.label")}
          hint={t("users.hint", { min: MIN_SEARCH_QUERY_LENGTH, max: MAX_ASSIGNEES })}
          getNoMatches={(search) => t("users.noMatches", { search })}
          multiple
          selected={users}
          onChange={onUsersChange}
        />
      ) : (
        <div className="space-y-2">
          <GroupPicker groups={offeredGroups} selected={groups} onChange={onGroupsChange} />
          {offeredGroups.length > 0 && (
            <p className="max-w-xl text-[13px] text-muted-foreground">{t("assignee.groupNote")}</p>
          )}
        </div>
      )}
    </>
  );
}
