"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";
import { twMerge } from "tailwind-merge";
import { Alert } from "@/core/components/ui/Alert";
import {
  getScopeSearchLabels,
  ScopeObjectSearch,
} from "@/core/permissions/components/ui/ScopeObjectSearch";
import { UserPicker } from "@/core/permissions/components/ui/UserPicker";
import { useScopeLabel } from "@/core/permissions/hooks";
import type { ObjectsByScope, Scope } from "@/core/permissions/types";
import { MIN_SEARCH_QUERY_LENGTH } from "@/core/users/constants";
import type { ScopeName } from "@/lib/permissions/names";

/** Selects the scope a role is assigned at. */
export function ScopePicker({
  scopes,
  objects,
  value,
  onChange,
}: {
  /** The scopes offered for the role. */
  scopes: ScopeName[];
  objects: ObjectsByScope;
  value: Scope | null;
  onChange: (scope: Scope) => void;
}) {
  const t = useTranslations("permissions.assign");
  const getScopeLabel = useScopeLabel();
  const warningId = useId();
  const radioName = useId();
  const searchLabels = value ? getScopeSearchLabels(value.name, t) : null;
  const searchOptions = value ? objects[value.name] : undefined;

  if (scopes.length === 0) {
    return <p className="max-w-xl text-sm text-muted-foreground">{t("scope.none")}</p>;
  }
  return (
    <div className="space-y-4">
      <fieldset className="grid grid-cols-[repeat(auto-fill,minmax(15rem,1fr))] gap-2.5">
        <legend className="sr-only">{t("steps.where")}</legend>
        {scopes.map((scope) => {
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
      {value && searchLabels && searchOptions && (
        <ScopeObjectSearch
          key={value.name}
          labels={searchLabels}
          options={searchOptions}
          value={value.object}
          onChange={(object) => onChange({ name: value.name, object })}
        />
      )}
      {/* Users are searched for on the server, so they have no list in the objects. */}
      {value?.name === "user" && (
        <UserPicker
          label={t("scope.users.which")}
          hint={t("scope.users.hint", { min: MIN_SEARCH_QUERY_LENGTH })}
          getNoMatches={(search) => t("scope.users.noMatches", { search })}
          selected={value.object ? [{ id: Number(value.object.id), name: value.object.name }] : []}
          onChange={([user]) =>
            onChange({
              name: "user",
              object: user ? { id: String(user.id), name: user.name } : null,
            })
          }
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
