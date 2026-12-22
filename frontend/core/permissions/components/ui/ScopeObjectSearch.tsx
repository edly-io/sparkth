"use client";

import { useTranslations } from "next-intl";
import { Combobox } from "@/core/components/ui/Combobox";
import { UserPicker } from "@/core/permissions/components/ui/UserPicker";
import { useOptionFilter } from "@/core/permissions/hooks";
import type { ScopeObject } from "@/core/permissions/types";
import { MIN_SEARCH_QUERY_LENGTH } from "@/core/users/constants";
import type { ScopeName } from "@/lib/permissions/names";

/** The text a scope's object search shows. */
interface ScopeSearchLabels {
  label: string;
  placeholder: string;
  listLabel: string;
  showAllLabel: string;
  getEmptyMessage: (search: string) => string;
}

/** The text the search for `scope`'s objects shows, or null for a scope the picker has no search for. */
export function getScopeSearchLabels(
  scope: ScopeName,
  t: ReturnType<typeof useTranslations<"permissions.assign">>,
): ScopeSearchLabels | null {
  switch (scope) {
    case "group":
      return {
        label: t("scope.groups.which"),
        placeholder: t("scope.groups.placeholder"),
        listLabel: t("groups.listLabel"),
        showAllLabel: t("groups.showAll"),
        getEmptyMessage: (search) => t("groups.noMatches", { search }),
      };
    case "plugin":
      return {
        label: t("scope.plugins.which"),
        placeholder: t("scope.plugins.placeholder"),
        listLabel: t("plugins.listLabel"),
        showAllLabel: t("plugins.showAll"),
        getEmptyMessage: (search) => t("plugins.noMatches", { search }),
      };
    case "role":
      return {
        label: t("scope.roles.which"),
        placeholder: t("scope.roles.placeholder"),
        listLabel: t("roles.listLabel"),
        showAllLabel: t("roles.showAll"),
        getEmptyMessage: (search) => t("roles.noMatches", { search }),
      };
    default:
      return null;
  }
}

/** Selects one of a scope's objects from a search. */
export function ScopeObjectSearch({
  labels,
  options,
  value,
  onChange,
}: {
  labels: ScopeSearchLabels;
  options: ScopeObject[];
  value: ScopeObject | null;
  onChange: (object: ScopeObject | null) => void;
}) {
  const { search, setSearch, matching } = useOptionFilter(options, (option) => option.name);

  return (
    <div className="max-w-xl">
      <Combobox
        label={labels.label}
        listLabel={labels.listLabel}
        placeholder={labels.placeholder}
        search={value?.name ?? search}
        onSearchChange={(text) => {
          setSearch(text);
          if (value) onChange(null);
        }}
        options={matching}
        getOptionKey={(option) => option.id}
        renderOption={(option) => (
          <span className="text-sm font-medium text-foreground">{option.name}</span>
        )}
        onChoose={(option) => {
          // The one chosen is shown in the box, so the search it came from is over.
          setSearch("");
          onChange(option);
        }}
        isOptionSelected={(option) => option.id === value?.id}
        showAllLabel={labels.showAllLabel}
        emptyMessage={labels.getEmptyMessage(search.trim())}
      />
    </div>
  );
}

/** Selects one user as a scope's object. Users are searched for on the server, so they have no list. */
export function UserScopeObjectSearch({
  value,
  onChange,
}: {
  value: ScopeObject | null;
  onChange: (user: ScopeObject | null) => void;
}) {
  const t = useTranslations("permissions.assign.scope.users");
  return (
    <UserPicker
      label={t("which")}
      hint={t("hint", { min: MIN_SEARCH_QUERY_LENGTH })}
      getNoMatches={(search) => t("noMatches", { search })}
      selected={value ? [{ id: Number(value.id), name: value.name }] : []}
      onChange={([user]) => onChange(user ? { id: String(user.id), name: user.name } : null)}
    />
  );
}
