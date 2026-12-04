"use client";

import type { ReactNode, RefObject } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Combobox } from "@/core/permissions/components/ui/Combobox";
import { UserOption } from "@/core/permissions/components/ui/UserOption";
import { MAX_USER_SEARCH_LENGTH } from "@/core/permissions/constants";
import { useUserSearch } from "@/core/permissions/hooks";
import type { UserSummary } from "@/core/users/client";

/** A search for users by name, username or email that chooses from what the server finds. */
export function UserSearchField({
  label,
  hint,
  getNoMatches,
  onChoose,
  multiple = false,
  isAdded = () => false,
  chosenName,
  onSearchChange,
  limitMessage,
  inputRef,
  children,
}: {
  label: string;
  hint: string;
  /** What to say when no user matches `search`. */
  getNoMatches: (search: string) => string;
  onChoose: (user: UserSummary) => void;
  /** Keeps the list open after a choice, so several users can be added. */
  multiple?: boolean;
  isAdded?: (user: UserSummary) => boolean;
  /** The user chosen, shown in the box until the search changes. */
  chosenName?: string;
  onSearchChange?: () => void;
  /** Said instead of listing users, when no more can be added. */
  limitMessage?: string;
  inputRef?: RefObject<HTMLInputElement | null>;
  /** Shown after an option, for example to mark one already added. */
  children?: (user: UserSummary) => ReactNode;
}) {
  const t = useTranslations("permissions.assign.users");
  const { token } = useAuth();
  const { search, setSearch, matching, isAnswered, isLoading, hasFailed } = useUserSearch(token);
  const identifier = search.trim();
  const getEmptyMessage = () => {
    if (limitMessage) return limitMessage;
    if (isAnswered) return getNoMatches(identifier);
    if (isLoading) return t("searching");
    return undefined;
  };

  return (
    <div className="space-y-2">
      <Combobox
        label={label}
        listLabel={t("listLabel")}
        placeholder={t("placeholder")}
        search={chosenName ?? search}
        onSearchChange={(text) => {
          setSearch(text);
          onSearchChange?.();
        }}
        options={limitMessage ? [] : matching}
        getOptionKey={(user) => user.id}
        renderOption={(user) => <UserOption user={user}>{children?.(user)}</UserOption>}
        onChoose={(user) => {
          // A single choice is shown in the box, so the search it came from is over.
          if (!multiple) setSearch("");
          onChoose(user);
        }}
        isOptionSelected={isAdded}
        multiple={multiple}
        description={hint}
        emptyMessage={getEmptyMessage()}
        maxLength={MAX_USER_SEARCH_LENGTH}
        inputRef={inputRef}
      />
      {hasFailed && <Alert severity="error">{t("searchFailed")}</Alert>}
    </div>
  );
}
