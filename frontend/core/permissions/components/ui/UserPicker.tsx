"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Avatar } from "@/core/components/ui/Avatar";
import { Combobox } from "@/core/permissions/components/ui/Combobox";
import { AddedMark, SelectedList } from "@/core/permissions/components/ui/SelectedList";
import {
  ASSIGNMENT_SEARCH_DELAY_MS,
  MAX_USER_SEARCH_RESULTS,
  MAX_USER_SEARCH_LENGTH,
  MIN_USER_SEARCH_LENGTH,
} from "@/core/permissions/constants";
import { listUsers, type UserSummary } from "@/core/users/client";

/** The status of the users search, with the last users it found and the text they were found for. */
interface UserSearch {
  status: "idle" | "loading" | "loaded" | "failed";
  users: UserSummary[];
  identifier: string;
}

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
  const [searchText, setSearchText] = useState("");
  const [search, setSearch] = useState<UserSearch>({ status: "idle", users: [], identifier: "" });
  const identifier = searchText.trim();
  const isSearching = identifier.length >= MIN_USER_SEARCH_LENGTH;

  useEffect(() => {
    if (!token || identifier.length < MIN_USER_SEARCH_LENGTH) {
      setSearch({ status: "idle", users: [], identifier: "" });
      return;
    }
    let active = true;
    const timer = setTimeout(() => {
      // The last users found stay listed until the answer comes.
      setSearch((current) => ({ ...current, status: "loading" }));
      listUsers(token, { identifier, limit: MAX_USER_SEARCH_RESULTS })
        .then((users) => {
          if (active) setSearch({ status: "loaded", users, identifier });
        })
        .catch((error: unknown) => {
          console.error("Searching users failed:", error);
          if (active) setSearch({ status: "failed", users: [], identifier });
        });
    }, ASSIGNMENT_SEARCH_DELAY_MS);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [token, identifier]);

  const selectedIds = new Set(selected.map(({ id }) => id));

  return (
    <div className="max-w-xl space-y-4">
      <div className="space-y-2">
        <Combobox
          label={t("label")}
          listLabel={t("listLabel")}
          placeholder={t("placeholder")}
          search={searchText}
          onSearchChange={setSearchText}
          options={isSearching ? search.users : []}
          getOptionKey={(user) => user.id}
          renderOption={(user) => (
            <span className="flex items-center gap-3">
              <Avatar name={user.name} />
              <span className="min-w-0 flex-1 break-words">
                <span className="block text-sm font-medium text-foreground">{user.name}</span>
                <span className="block text-[13px] text-muted-foreground">
                  {user.email} · {user.username}
                </span>
              </span>
              {selectedIds.has(user.id) && <AddedMark />}
            </span>
          )}
          onChoose={(user) => onChange([...selected, user])}
          isOptionDisabled={(user) => selectedIds.has(user.id)}
          multiple
          description={t("hint", { min: MIN_USER_SEARCH_LENGTH })}
          // Only an answer for the text now in the box says that no one matches it.
          noMatchesMessage={
            search.status === "loaded" && search.identifier === identifier
              ? t("noMatches", { search: identifier })
              : undefined
          }
          maxLength={MAX_USER_SEARCH_LENGTH}
          inputRef={searchBox}
        />
        {search.status === "failed" && <Alert severity="error">{t("searchFailed")}</Alert>}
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
