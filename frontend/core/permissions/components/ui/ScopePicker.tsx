"use client";

import { useId, useMemo, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { twMerge } from "tailwind-merge";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Combobox } from "@/core/permissions/components/ui/Combobox";
import { UserOption } from "@/core/permissions/components/ui/UserOption";
import { MAX_USER_SEARCH_LENGTH, MIN_USER_SEARCH_LENGTH } from "@/core/permissions/constants";
import { useOptionFilter, useUserSearch } from "@/core/permissions/hooks";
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

/**
 * Lets the user choose where a role applies: a scope and, for one plugin, group, role or user, which
 * one. Warns that the whole platform applies everywhere.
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
  plugins: PluginState[];
  value: ScopeChoice | null;
  onChange: (choice: ScopeChoice) => void;
}) {
  const t = useTranslations("permissions.assign");
  const warningId = useId();
  const radioName = useId();
  // Built once per list, so the search sees the same options on every render and keeps its highlight.
  const pluginObjects = useMemo(
    () => plugins.map((plugin) => ({ id: plugin.plugin_name, name: displayNameOf(plugin) })),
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

  return (
    <div className="space-y-4">
      <fieldset className="grid grid-cols-[repeat(auto-fill,minmax(15rem,1fr))] gap-2.5">
        <legend className="sr-only">{t("steps.scope")}</legend>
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
              {t(`scope.${scope}.title`)}
            </span>
            <span className="mt-1 block text-[13px] text-muted-foreground">
              {t(`scope.${scope}.description`)}
            </span>
          </label>
        ))}
      </fieldset>
      {value?.scope === "plugin" && (
        <ObjectSearch
          kind="plugins"
          options={pluginObjects}
          value={value.object}
          onChange={(object) => onChange({ scope: "plugin", object })}
        />
      )}
      {value?.scope === "group" && (
        <ObjectSearch
          kind="groups"
          options={groupObjects}
          value={value.object}
          onChange={(object) => onChange({ scope: "group", object })}
        />
      )}
      {value?.scope === "role" && (
        <ObjectSearch
          kind="roles"
          options={roleObjects}
          value={value.object}
          onChange={(object) => onChange({ scope: "role", object })}
        />
      )}
      {value?.scope === "user" && (
        <UserSearch
          value={value.object}
          onChange={(object) => onChange({ scope: "user", object })}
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
 * A search over the plugins, groups or roles that chooses one; changing the search forgets the one
 * chosen.
 */
function ObjectSearch({
  kind,
  options,
  value,
  onChange,
}: {
  kind: "plugins" | "groups" | "roles";
  options: ScopeObject[];
  value: ScopeObject | null;
  onChange: (object: ScopeObject | null) => void;
}) {
  const t = useTranslations("permissions.assign");
  const { search, setSearch, matching } = useOptionFilter(options, (option) => option.name);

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

/**
 * A search over the users that chooses one. The box shows the user chosen without searching for
 * them again; typing starts a new search and forgets the choice.
 */
function UserSearch({
  value,
  onChange,
}: {
  value: ScopeObject | null;
  onChange: (object: ScopeObject | null) => void;
}) {
  const t = useTranslations("permissions.assign");
  const { token } = useAuth();
  const { search, setSearch, matching, isAnswered, hasFailed } = useUserSearch(token);

  return (
    <div className="max-w-xl space-y-2">
      <Combobox
        label={t("where.users.which")}
        listLabel={t("users.listLabel")}
        placeholder={t("users.placeholder")}
        search={value?.name ?? search}
        onSearchChange={(text) => {
          setSearch(text);
          if (value) onChange(null);
        }}
        options={value ? [] : matching}
        getOptionKey={(user) => user.id}
        renderOption={(user) => <UserOption user={user} />}
        onChoose={(user) => onChange({ id: String(user.id), name: user.name })}
        description={t("where.users.hint", { min: MIN_USER_SEARCH_LENGTH })}
        noMatchesMessage={
          !value && isAnswered ? t("users.noMatches", { search: search.trim() }) : undefined
        }
        maxLength={MAX_USER_SEARCH_LENGTH}
      />
      {!value && hasFailed && <Alert severity="error">{t("users.searchFailed")}</Alert>}
    </div>
  );
}

function strong(chunks: ReactNode) {
  return <strong className="font-semibold">{chunks}</strong>;
}
