"use client";

import { useId } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { Combobox } from "@/core/components/ui/Combobox";
import { useOptionFilter } from "@/core/permissions/hooks";
import { RiskChips } from "@/core/permissions/components/ui/RiskChips";
import { getRolePath } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { RoleResponse } from "@/core/permissions/types";

/** Searches the roles and chooses one, shown with a link to its page. */
export function RolePicker({
  roles,
  selected,
  onChange,
}: {
  roles: RoleResponse[];
  selected: RoleResponse | null;
  onChange: (role: RoleResponse) => void;
}) {
  const t = useTranslations("permissions");
  const selectedLabelId = useId();
  const { search, setSearch, matching } = useOptionFilter(
    roles,
    (role) => `${formatRoleName(role.name)} ${role.description ?? ""}`,
  );

  if (roles.length === 0)
    return <p className="text-sm text-muted-foreground">{t("roles.empty")}</p>;

  return (
    <div className="max-w-xl space-y-4">
      <Combobox
        label={t("assign.roles.label")}
        listLabel={t("assign.roles.listLabel")}
        placeholder={t("assign.roles.placeholder")}
        search={search}
        onSearchChange={setSearch}
        options={matching}
        getOptionKey={(role) => role.id}
        renderOption={(role) => <RoleSummary role={role} />}
        onChoose={onChange}
        isOptionSelected={(role) => role.id === selected?.id}
        showAllLabel={t("assign.roles.showAll")}
        emptyMessage={t("assign.roles.noMatches", { search: search.trim() })}
      />
      {selected && (
        <div className="space-y-2">
          <p id={selectedLabelId} className="text-sm font-medium text-foreground">
            {t("assign.roles.selected")}
          </p>
          <section
            aria-labelledby={selectedLabelId}
            className="flex items-start gap-3 rounded-xl border border-primary-500 bg-primary-50/50 px-4 py-3.5 dark:bg-primary-500/10"
          >
            <div className="min-w-0 flex-1">
              <RoleSummary role={selected} />
            </div>
            <Link
              href={getRolePath(selected.id)}
              target="_blank"
              className="shrink-0 text-sm font-medium text-primary-700 underline hover:text-primary-800"
            >
              {t("assign.roles.view")}{" "}
              <span className="sr-only">{t("assign.roles.opensInNewTab")}</span>
            </Link>
          </section>
        </div>
      )}
    </div>
  );
}

/** A role as the picker shows it. */
function RoleSummary({ role }: { role: RoleResponse }) {
  const t = useTranslations("permissions.assign.roles");
  return (
    <span className="block space-y-0.5">
      <span className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-semibold text-foreground">{formatRoleName(role.name)}</span>
        <span className="text-[13px] text-muted-foreground">
          {t("permissionCount", { count: role.permissions.length })}
        </span>
        <RiskChips risks={role.risks} />
      </span>
      {role.description && (
        <span className="block text-[13px] text-muted-foreground">{role.description}</span>
      )}
    </span>
  );
}
