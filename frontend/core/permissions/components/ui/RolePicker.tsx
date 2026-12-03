"use client";

import { useId } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { Combobox } from "@/core/permissions/components/ui/Combobox";
import { useOptionFilter } from "@/core/permissions/hooks";
import { RiskChips } from "@/core/permissions/components/ui/RiskChips";
import { getRolePath } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { RoleResponse } from "@/core/permissions/types";

/** Lets the user search the roles and select one, and links to the selected role's page. */
export function RolePicker({
  roles,
  selected,
  onSelect,
}: {
  roles: RoleResponse[];
  selected: RoleResponse | null;
  onSelect: (role: RoleResponse) => void;
}) {
  const t = useTranslations("permissions.assign.roles");
  const tRoles = useTranslations("permissions.roles");
  const selectedLabelId = useId();
  const { search, setSearch, matching } = useOptionFilter(
    roles,
    (role) => `${formatRoleName(role.name)} ${role.description ?? ""}`,
  );

  if (roles.length === 0) return <p className="text-sm text-muted-foreground">{tRoles("empty")}</p>;

  return (
    <div className="max-w-xl space-y-4">
      <Combobox
        label={t("label")}
        listLabel={t("listLabel")}
        placeholder={t("placeholder")}
        search={search}
        onSearchChange={setSearch}
        options={matching}
        getOptionKey={(role) => role.id}
        renderOption={(role) => <RoleSummary role={role} />}
        onChoose={onSelect}
        showAllLabel={t("showAll")}
        noMatchesMessage={t("noMatches", { search: search.trim() })}
      />
      {selected && (
        <div className="space-y-2">
          <p id={selectedLabelId} className="text-sm font-medium text-foreground">
            {t("selected")}
          </p>
          <section
            aria-labelledby={selectedLabelId}
            className="flex items-start gap-3 rounded-xl border border-primary-500 bg-primary-50/50 px-4 py-3.5"
          >
            <div className="min-w-0 flex-1">
              <RoleSummary role={selected} />
            </div>
            <Link
              href={getRolePath(selected.id)}
              target="_blank"
              className="shrink-0 text-sm font-medium text-primary-700 underline hover:text-primary-800"
            >
              {t("view")} <span className="sr-only">{t("opensInNewTab")}</span>
            </Link>
          </section>
        </div>
      )}
    </div>
  );
}

/** A role's name, permission count, risks and description. */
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
