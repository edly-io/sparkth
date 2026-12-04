"use client";

import { useRef } from "react";
import { useTranslations } from "next-intl";
import { Combobox } from "@/core/permissions/components/ui/Combobox";
import { OptionText } from "@/core/permissions/components/ui/OptionText";
import { AddedMark, SelectedList } from "@/core/permissions/components/ui/SelectedList";
import { MAX_ASSIGNEES } from "@/core/permissions/constants";
import { useOptionFilter } from "@/core/permissions/hooks";
import type { GroupResponse } from "@/core/permissions/types";

/** Searches the groups and adds each one chosen to a list, up to the most one assignment takes. */
export function GroupPicker({
  groups,
  selected,
  onChange,
}: {
  groups: GroupResponse[];
  selected: GroupResponse[];
  onChange: (groups: GroupResponse[]) => void;
}) {
  const t = useTranslations("permissions");
  const searchBox = useRef<HTMLInputElement>(null);
  const { search, setSearch, matching } = useOptionFilter(
    groups,
    (group) => `${group.name} ${group.description ?? ""}`,
  );
  const addedIds = new Set(selected.map(({ id }) => id));
  const isAdded = (group: GroupResponse) => addedIds.has(group.id);
  const isFull = selected.length >= MAX_ASSIGNEES;

  if (groups.length === 0) {
    return <p className="text-sm text-muted-foreground">{t("groups.empty")}</p>;
  }

  return (
    <div className="max-w-xl space-y-4">
      <Combobox
        label={t("assign.groups.label")}
        listLabel={t("assign.groups.listLabel")}
        placeholder={t("assign.groups.placeholder")}
        search={search}
        onSearchChange={setSearch}
        options={isFull ? [] : matching}
        getOptionKey={(group) => group.id}
        renderOption={(group) => (
          <span className="flex items-center gap-3">
            <OptionText name={group.name} detail={group.description} />
            {isAdded(group) && <AddedMark />}
          </span>
        )}
        onChoose={(group) => onChange([...selected, group])}
        isOptionSelected={isAdded}
        multiple
        showAllLabel={t("assign.groups.showAll")}
        emptyMessage={
          isFull
            ? t("assign.groups.limitReached", { max: MAX_ASSIGNEES })
            : t("assign.groups.noMatches", { search: search.trim() })
        }
        inputRef={searchBox}
      />
      <SelectedList
        label={t("assign.groups.selectedLabel")}
        items={selected}
        onChange={onChange}
        focusAfterRemove={searchBox}
      />
    </div>
  );
}
