"use client";

import { useRef } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Avatar } from "@/core/components/ui/Avatar";
import { Combobox } from "@/core/permissions/components/ui/Combobox";
import { OptionText } from "@/core/permissions/components/ui/OptionText";
import { SelectedList } from "@/core/permissions/components/ui/SelectedList";
import { MAX_ASSIGNEES, MAX_SEARCH_QUERY_LENGTH } from "@/core/permissions/constants";
import { useUserSearch } from "@/core/permissions/hooks";
import type { UserSummary } from "@/core/users/client";

/** A user chosen in the picker, by the id and name it needs. */
export type ChosenUser = Pick<UserSummary, "id" | "name">;

/**
 * A search for users by name, username or email. With `multiple` it adds each user chosen to a
 * list, up to the most one assignment takes; without, it chooses one and shows them in the box.
 */
export function UserPicker({
  label,
  hint,
  getNoMatches,
  multiple = false,
  selected,
  onChange,
}: {
  label: string;
  hint: string;
  /** What to say when no user matches `search`. */
  getNoMatches: (search: string) => string;
  multiple?: boolean;
  selected: ChosenUser[];
  onChange: (users: ChosenUser[]) => void;
}) {
  const t = useTranslations("permissions.assign.users");
  const tSelection = useTranslations("permissions.assign.selection");
  const { token } = useAuth();
  const searchBox = useRef<HTMLInputElement>(null);
  const { search, setSearch, matching, isAnswered, isLoading, hasFailed } = useUserSearch(token);
  const addedIds = new Set(selected.map(({ id }) => id));
  const isAdded = (user: ChosenUser) => addedIds.has(user.id);
  const isFull = multiple && selected.length >= MAX_ASSIGNEES;
  const chosen = multiple ? undefined : selected[0];

  const getEmptyMessage = () => {
    if (isFull) return t("limitReached", { max: MAX_ASSIGNEES });
    if (isAnswered) return getNoMatches(search.trim());
    if (isLoading) return t("searching");
    return undefined;
  };

  return (
    <div className="max-w-xl space-y-4">
      <div className="space-y-2">
        <Combobox
          label={label}
          listLabel={t("listLabel")}
          placeholder={t("placeholder")}
          search={chosen?.name ?? search}
          onSearchChange={(text) => {
            setSearch(text);
            // One user is chosen at a time, so a new search forgets them.
            if (chosen) onChange([]);
          }}
          options={isFull ? [] : matching}
          getOptionKey={(user) => user.id}
          renderOption={(user) => (
            <span className="flex items-center gap-3">
              <Avatar name={user.name} />
              <OptionText name={user.name} detail={`${user.email} · ${user.username}`} />
            </span>
          )}
          onChoose={(user) => {
            if (multiple) {
              onChange([...selected, user]);
            } else {
              // The user chosen is shown in the box, so the search they came from is over.
              setSearch("");
              onChange([user]);
            }
          }}
          isOptionSelected={isAdded}
          selectedLabel={multiple ? tSelection("added") : undefined}
          multiple={multiple}
          description={hint}
          emptyMessage={getEmptyMessage()}
          maxLength={MAX_SEARCH_QUERY_LENGTH}
          inputRef={searchBox}
        />
        {hasFailed && <Alert severity="error">{t("searchFailed")}</Alert>}
      </div>
      {multiple && (
        <SelectedList
          label={t("selectedLabel")}
          items={selected}
          onChange={onChange}
          focusAfterRemove={searchBox}
        />
      )}
    </div>
  );
}
