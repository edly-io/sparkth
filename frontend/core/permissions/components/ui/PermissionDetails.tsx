"use client";

import Link from "next/link";
import { X } from "lucide-react";
import { useTranslations } from "next-intl";
import { Alert } from "@/core/components/ui/Alert";
import { Sheet, SheetContent, SheetTitle } from "@/core/components/ui/Sheet";
import { getRolePath } from "@/core/permissions/paths";
import { formatRoleName } from "@/core/permissions/roleDisplay";
import type { PermissionResponse, RoleResponse } from "@/core/permissions/types";

/**
 * A side panel describing `permission`, its risks explained and the roles it is granted to,
 * `grantedRoles`. The page behind it stays usable, and Escape closes it.
 */
export function PermissionDetails({
  permission,
  grantedRoles,
  onClose,
}: {
  permission: PermissionResponse;
  grantedRoles: RoleResponse[];
  onClose: () => void;
}) {
  const t = useTranslations("permissions.roles.compare.details");
  const tRisks = useTranslations("permissions.risks");
  return (
    <Sheet open modal={false} onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        hideCloseButton
        aria-describedby={undefined}
        // Clicking another permission switches the panel to it rather than closing it.
        onInteractOutside={(event) => event.preventDefault()}
        className="w-full max-w-[400px] space-y-6 overflow-y-auto p-6"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              {permission.category}
            </p>
            <SheetTitle className="text-xl font-bold text-foreground">
              {permission.label}
            </SheetTitle>
            <code className="block text-sm text-muted-foreground">{permission.name}</code>
          </div>
          <button
            type="button"
            aria-label={t("close")}
            onClick={onClose}
            className="rounded-lg p-2 text-muted-foreground hover:bg-surface-variant"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>
        <p className="text-sm text-foreground">{permission.description}</p>
        {permission.risks.map((risk) => (
          <Alert key={risk} severity="warning" role="note" title={tRisks(risk)}>
            {tRisks(`explanations.${risk}`)}
          </Alert>
        ))}
        <section className="space-y-2">
          <h3 className="text-sm font-semibold text-foreground">{t("grantedRoles")}</h3>
          {grantedRoles.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("noGrantedRoles")}</p>
          ) : (
            <ul className="flex flex-wrap gap-2">
              {grantedRoles.map((role) => (
                <li key={role.id}>
                  <Link
                    href={getRolePath(role.id)}
                    className="block rounded-full border border-border bg-surface-variant px-2.5 py-1 text-sm font-medium text-foreground hover:underline"
                  >
                    {formatRoleName(role.name)}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      </SheetContent>
    </Sheet>
  );
}
