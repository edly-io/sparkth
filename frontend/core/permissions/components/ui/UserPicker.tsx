"use client";

import { useRef } from "react";
import { useTranslations } from "next-intl";
import { AddedMark, SelectedList } from "@/core/permissions/components/ui/SelectedList";
import { UserSearchField } from "@/core/permissions/components/ui/UserSearchField";
import { MAX_ASSIGNEES, MIN_USER_SEARCH_LENGTH } from "@/core/permissions/constants";
import type { UserSummary } from "@/core/users/client";

/** A search for users that adds each one chosen to a list, up to the most one assignment takes. */
export function UserPicker({
  selected,
  onChange,
}: {
  selected: UserSummary[];
  onChange: (users: UserSummary[]) => void;
}) {
  const t = useTranslations("permissions.assign.users");
  const searchBox = useRef<HTMLInputElement>(null);
  const addedIds = new Set(selected.map(({ id }) => id));
  const isAdded = (user: UserSummary) => addedIds.has(user.id);

  return (
    <div className="max-w-xl space-y-4">
      <UserSearchField
        label={t("label")}
        hint={t("hint", { min: MIN_USER_SEARCH_LENGTH, max: MAX_ASSIGNEES })}
        getNoMatches={(search) => t("noMatches", { search })}
        onChoose={(user) => onChange([...selected, user])}
        multiple
        isAdded={isAdded}
        limitMessage={
          selected.length >= MAX_ASSIGNEES ? t("limitReached", { max: MAX_ASSIGNEES }) : undefined
        }
        inputRef={searchBox}
      >
        {(user) => isAdded(user) && <AddedMark />}
      </UserSearchField>
      <SelectedList
        label={t("selectedLabel")}
        items={selected}
        onChange={onChange}
        focusAfterRemove={searchBox}
      />
    </div>
  );
}
