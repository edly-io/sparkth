"use client";

import { useId, useMemo, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { twMerge } from "tailwind-merge";
import { Alert } from "@/core/components/ui/Alert";
import { Combobox } from "@/core/permissions/components/ui/Combobox";
import { UserPicker } from "@/core/permissions/components/ui/UserPicker";
import { MIN_SEARCH_QUERY_LENGTH } from "@/core/permissions/constants";
import { useOptionFilter } from "@/core/permissions/hooks";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import { displayNameOf } from "@/core/plugins/metadata";
import type { PluginState } from "@/core/plugins/types";
import type {
  GroupResponse,
  RoleResponse,
  Scope,
  ScopeChoice,
  ScopeObject,
} from "@/core/permissions/types";

/** The scopes a role can be given at, in the order the picker shows them. */
const OFFERED_SCOPES = [
  "plugin",
  "group",
  "role",
  "user",
  "whitelist",
  "global",
] as const satisfies readonly Scope[];

/** The scopes whose object is picked from a list already loaded; a user is searched for instead. */
const OBJECT_SCOPES = ["plugin", "group", "role"] as const satisfies readonly Scope[];

/**
 * Lets the user choose where a role applies: a scope and, for one plugin, group, role or user, which
 * one. Warns that the whole platform applies everywhere. `plugins` is null when they could not
 * be loaded.
 */
export function ScopePicker({
  roles,
  groups,
  plugins,
  value,
  onChange,
}: {
  roles: RoleResponse[];
  groups: GroupResponse[];
  plugins: PluginState[] | null;
  value: ScopeChoice | null;
  onChange: (choice: ScopeChoice) => void;
}) {
  const t = useTranslations("permissions.assign");
  const tScopes = useTranslations("permissions.people.scopes");
  const warningId = useId();
  const radioName = useId();
  // Built once per list, so the search sees the same options on every render and keeps its highlight.
  const pluginObjects = useMemo(
    () =>
      (plugins ?? []).map((plugin) => ({ id: plugin.plugin_name, name: displayNameOf(plugin) })),
    [plugins],
  );
  const groupObjects = useMemo(
    () => groups.map((group) => ({ id: String(group.id), name: group.name })),
    [groups],
  );
  const roleObjects = useMemo(
    () => roles.map((role) => ({ id: String(role.id), name: formatRoleName(role.name) })),
    [roles],
  );

  const objectsByScope = { plugin: pluginObjects, group: groupObjects, role: roleObjects };
  const objectScope = OBJECT_SCOPES.find((scope) => scope === value?.scope);

  return (
    <div className="space-y-4">
      <fieldset className="grid grid-cols-[repeat(auto-fill,minmax(15rem,1fr))] gap-2.5">
        <legend className="sr-only">{t("steps.where")}</legend>
        {OFFERED_SCOPES.map((scope) => (
          <label
            key={scope}
            className={twMerge(
              "cursor-pointer rounded-xl border bg-card px-4 py-3 focus-within:ring-2 focus-within:ring-primary-500",
              value?.scope === scope
                ? "border-primary-500 bg-primary-50 ring-1 ring-primary-500 dark:bg-primary-500/10"
                : "border-border hover:border-primary-300",
            )}
          >
            <input
              type="radio"
              name={radioName}
              className="sr-only"
              checked={value?.scope === scope}
              onChange={() => onChange({ scope, object: null })}
              aria-describedby={
                scope === "global" && value?.scope === "global" ? warningId : undefined
              }
            />
            <span className="block text-[15px] font-semibold text-foreground">
              {tScopes(scope)}
            </span>
            <span className="mt-1 block text-[13px] text-muted-foreground">
              {t(`scope.${scope}.description`)}
            </span>
          </label>
        ))}
      </fieldset>
      {objectScope === "plugin" && plugins === null ? (
        <Alert severity="error" className="max-w-xl">
          {t("scope.plugins.loadFailed")}
        </Alert>
      ) : (
        objectScope && (
          <ObjectSearch
            key={objectScope}
            scope={objectScope}
            options={objectsByScope[objectScope]}
            value={value?.object ?? null}
            onChange={(object) => onChange({ scope: objectScope, object })}
          />
        )
      )}
      {value?.scope === "user" && (
        <UserPicker
          label={t("scope.users.which")}
          hint={t("scope.users.hint", { min: MIN_SEARCH_QUERY_LENGTH })}
          getNoMatches={(search) => t("scope.users.noMatches", { search })}
          selected={value.object ? [{ id: Number(value.object.id), name: value.object.name }] : []}
          onChange={([user]) =>
            onChange({
              scope: "user",
              object: user ? { id: String(user.id), name: user.name } : null,
            })
          }
        />
      )}
      {value?.scope === "global" && (
        <Alert id={warningId} severity="warning" role="note" className="max-w-xl">
          {t.rich("scope.global.warning", { strong })}
        </Alert>
      )}
    </div>
  );
}

/**
 * A search over the plugins, groups or roles, whichever `scope` names, that chooses one; changing the
 * search forgets the one chosen.
 */
function ObjectSearch({
  scope,
  options,
  value,
  onChange,
}: {
  scope: (typeof OBJECT_SCOPES)[number];
  options: ScopeObject[];
  value: ScopeObject | null;
  onChange: (object: ScopeObject | null) => void;
}) {
  const t = useTranslations("permissions.assign");
  const { search, setSearch, matching } = useOptionFilter(options, (option) => option.name);
  const kind = `${scope}s` as const;

  return (
    <div className="max-w-xl">
      <Combobox
        label={t(`scope.${kind}.which`)}
        listLabel={t(`${kind}.listLabel`)}
        placeholder={t(`scope.${kind}.placeholder`)}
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
        showAllLabel={t(`${kind}.showAll`)}
        emptyMessage={t(`${kind}.noMatches`, { search: search.trim() })}
      />
    </div>
  );
}

function strong(chunks: ReactNode) {
  return <strong className="font-semibold">{chunks}</strong>;
}
