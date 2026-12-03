"use client";

import { useRef } from "react";
import { useTranslations } from "next-intl";
import { Combobox } from "@/core/permissions/components/ui/Combobox";
import { useOptionFilter } from "@/core/permissions/hooks";
import { AddedMark, SelectedList } from "@/core/permissions/components/ui/SelectedList";
import type { GroupResponse } from "@/core/permissions/types";

/** Lets the user search the groups and pick several, and lists the groups picked so far. */
export function GroupPicker({
  groups,
  selected,
  onChange,
}: {
  groups: GroupResponse[];
  selected: GroupResponse[];
  onChange: (groups: GroupResponse[]) => void;
}) {
  const t = useTranslations("permissions.assign.groups");
  const tGroups = useTranslations("permissions.groups");
  const searchBox = useRef<HTMLInputElement>(null);
  const { search, setSearch, matching } = useOptionFilter(
    groups,
    (group) => `${group.name} ${group.description ?? ""}`,
  );
  const selectedIds = new Set(selected.map(({ id }) => id));

  if (groups.length === 0) {
    return <p className="text-sm text-muted-foreground">{tGroups("empty")}</p>;
  }

  return (
    <div className="max-w-xl space-y-4">
      <Combobox
        label={t("label")}
        listLabel={t("listLabel")}
        placeholder={t("placeholder")}
        search={search}
        onSearchChange={setSearch}
        options={matching}
        getOptionKey={(group) => group.id}
        renderOption={(group) => (
          <span className="flex items-center gap-3">
            <span className="min-w-0 flex-1 break-words">
              <span className="block text-sm font-medium text-foreground">{group.name}</span>
              {group.description && (
                <span className="block text-[13px] text-muted-foreground">{group.description}</span>
              )}
            </span>
            {selectedIds.has(group.id) && <AddedMark />}
          </span>
        )}
        onChoose={(group) => onChange([...selected, group])}
        isOptionDisabled={(group) => selectedIds.has(group.id)}
        multiple
        showAllLabel={t("showAll")}
        noMatchesMessage={t("noMatches", { search: search.trim() })}
        inputRef={searchBox}
      />
      <SelectedList
        label={t("selectedLabel")}
        items={selected}
        onUnselect={(group) => {
          onChange(selected.filter(({ id }) => id !== group.id));
          searchBox.current?.focus();
        }}
      />
    </div>
  );
}
