"use client";

import { useId, useMemo } from "react";
import { useTranslations } from "next-intl";
import { twMerge } from "tailwind-merge";
import { Alert } from "@/core/components/ui/Alert";
import { Combobox } from "@/core/components/ui/Combobox";
import { OBJECTLESS_SCOPES } from "@/core/permissions/constants";
import { useOptionFilter, useScopeLabel } from "@/core/permissions/hooks";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import { displayNameOf } from "@/core/plugins/metadata";
import type { PluginState } from "@/core/plugins/types";
import type { GroupResponse, RoleResponse, Scope, ScopeObject } from "@/core/permissions/types";

/** The type of object a scope names, spelled as the catalog section its search takes words from. */
type ObjectType = "plugins" | "groups" | "roles";

/** The scopes that name one of their objects, with the type of object each names. */
const OBJECT_TYPES: Record<string, ObjectType | undefined> = {
  plugin: "plugins",
  group: "groups",
  role: "roles",
};

/**
 * Lets the user choose where a role applies: one of `scopes`, and which plugin, group or role for
 * those three. A scope whose object it cannot ask for is left out. `plugins` is null when they
 * could not be loaded.
 */
export function ScopePicker({
  scopes,
  roles,
  groups,
  plugins,
  value,
  onChange,
}: {
  /** The scopes the role can be given at. */
  scopes: string[];
  roles: RoleResponse[];
  groups: GroupResponse[];
  plugins: PluginState[] | null;
  value: Scope | null;
  onChange: (scope: Scope) => void;
}) {
  const t = useTranslations("permissions.assign");
  const getScopeLabel = useScopeLabel();
  const warningId = useId();
  const radioName = useId();
  const objectType = value ? OBJECT_TYPES[value.name] : undefined;
  const pluginsFailed = objectType === "plugins" && plugins === null;
  // Built once per scope and list, so the search sees the same options on every render and keeps
  // its highlight.
  const objects = useMemo((): ScopeObject[] => {
    switch (objectType) {
      case "plugins":
        return (plugins ?? []).map((plugin) => ({
          id: plugin.plugin_name,
          name: displayNameOf(plugin),
        }));
      case "groups":
        return groups.map((group) => ({ id: String(group.id), name: group.name }));
      case "roles":
        return roles.map((role) => ({ id: String(role.id), name: formatRoleName(role.name) }));
      default:
        return [];
    }
  }, [objectType, plugins, groups, roles]);
  const offeredScopes = scopes.filter(
    (scope) => OBJECTLESS_SCOPES.includes(scope) || scope in OBJECT_TYPES,
  );

  if (offeredScopes.length === 0) {
    return <p className="max-w-xl text-sm text-muted-foreground">{t("scope.none")}</p>;
  }
  return (
    <div className="space-y-4">
      <fieldset className="grid grid-cols-[repeat(auto-fill,minmax(15rem,1fr))] gap-2.5">
        <legend className="sr-only">{t("steps.where")}</legend>
        {offeredScopes.map((scope) => {
          // The scope comes from the API, so the catalog may have no description for it.
          const descriptionKey = `scope.${scope}.description` as Parameters<typeof t.has>[0];
          return (
            <label
              key={scope}
              className={twMerge(
                "cursor-pointer rounded-xl border bg-card px-4 py-3 focus-within:ring-2 focus-within:ring-primary-500",
                value?.name === scope
                  ? "border-primary-500 bg-primary-50 ring-1 ring-primary-500 dark:bg-primary-500/10"
                  : "border-border hover:border-primary-300",
              )}
            >
              <input
                type="radio"
                name={radioName}
                className="sr-only"
                checked={value?.name === scope}
                onChange={() => onChange({ name: scope, object: null })}
                aria-describedby={
                  scope === "global" && value?.name === "global" ? warningId : undefined
                }
              />
              <span className="block text-[15px] font-semibold text-foreground">
                {getScopeLabel(scope)}
              </span>
              {t.has(descriptionKey) && (
                <span className="mt-1 block text-[13px] text-muted-foreground">
                  {t(descriptionKey)}
                </span>
              )}
            </label>
          );
        })}
      </fieldset>
      {pluginsFailed && (
        <Alert severity="error" className="max-w-xl">
          {t("scope.plugins.loadFailed")}
        </Alert>
      )}
      {value && objectType && !pluginsFailed && (
        <ObjectSearch
          key={value.name}
          objectType={objectType}
          options={objects}
          value={value.object}
          onChange={(object) => onChange({ name: value.name, object })}
        />
      )}
      {value?.name === "global" && (
        <Alert id={warningId} severity="warning" role="note" className="max-w-xl">
          {t.rich("scope.global.warning", {
            strong: (chunks) => <strong className="font-semibold">{chunks}</strong>,
          })}
        </Alert>
      )}
    </div>
  );
}

/**
 * A search over the plugins, the groups or the roles that chooses one; changing the search forgets
 * the one chosen.
 */
function ObjectSearch({
  objectType,
  options,
  value,
  onChange,
}: {
  objectType: ObjectType;
  options: ScopeObject[];
  value: ScopeObject | null;
  onChange: (object: ScopeObject | null) => void;
}) {
  const t = useTranslations("permissions.assign");
  const { search, setSearch, matching } = useOptionFilter(options, (option) => option.name);

  return (
    <div className="max-w-xl">
      <Combobox
        label={t(`scope.${objectType}.which`)}
        listLabel={t(`${objectType}.listLabel`)}
        placeholder={t(`scope.${objectType}.placeholder`)}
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
        showAllLabel={t(`${objectType}.showAll`)}
        emptyMessage={t(`${objectType}.noMatches`, { search: search.trim() })}
      />
    </div>
  );
}
