"use client";

import { useRef } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Combobox } from "@/core/permissions/components/ui/Combobox";
import { AddedMark, SelectedList } from "@/core/permissions/components/ui/SelectedList";
import { UserOption } from "@/core/permissions/components/ui/UserOption";
import { MAX_USER_SEARCH_LENGTH, MIN_USER_SEARCH_LENGTH } from "@/core/permissions/constants";
import { useUserSearch } from "@/core/permissions/hooks";
import type { UserSummary } from "@/core/users/client";

/** A search for users by name, username or email, and the users selected so far. */
export function UserPicker({
  selected,
  onChange,
}: {
  selected: UserSummary[];
  onChange: (users: UserSummary[]) => void;
}) {
  const t = useTranslations("permissions.assign.users");
  const { token } = useAuth();
  const searchBox = useRef<HTMLInputElement>(null);
  const { search, setSearch, matching, isAnswered, hasFailed } = useUserSearch(token);
  const identifier = search.trim();

  const selectedIds = new Set(selected.map(({ id }) => id));

  return (
    <div className="max-w-xl space-y-4">
      <div className="space-y-2">
        <Combobox
          label={t("label")}
          listLabel={t("listLabel")}
          placeholder={t("placeholder")}
          search={search}
          onSearchChange={setSearch}
          options={matching}
          getOptionKey={(user) => user.id}
          renderOption={(user) => (
            <UserOption user={user}>{selectedIds.has(user.id) && <AddedMark />}</UserOption>
          )}
          onChoose={(user) => onChange([...selected, user])}
          isOptionDisabled={(user) => selectedIds.has(user.id)}
          multiple
          description={t("hint", { min: MIN_USER_SEARCH_LENGTH })}
          noMatchesMessage={isAnswered ? t("noMatches", { search: identifier }) : undefined}
          maxLength={MAX_USER_SEARCH_LENGTH}
          inputRef={searchBox}
        />
        {hasFailed && <Alert severity="error">{t("searchFailed")}</Alert>}
      </div>
      <SelectedList
        label={t("selectedLabel")}
        items={selected}
        onUnselect={(user) => {
          onChange(selected.filter(({ id }) => id !== user.id));
          searchBox.current?.focus();
        }}
      />
    </div>
  );
}
