"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { Button } from "@/core/components/ui/Button";
import { PEOPLE_AND_ACCESS_PATH } from "@/core/permissions/paths";

interface StepActionsProps {
  /** The words on the step's own button, such as Next. */
  label: string;
  onClick: () => void;
  disabled: boolean;
  loading?: boolean;
  /** Left out on the first step, which has no Back button. */
  onBack?: () => void;
}

/** The row of actions under a step of the Assign role page: Cancel, Back and the step's own button. */
export function StepActions({
  label,
  onClick,
  disabled,
  loading = false,
  onBack,
}: StepActionsProps) {
  const t = useTranslations("permissions.assign");
  return (
    <div className="mt-8 flex flex-wrap items-center gap-3 border-t border-border pt-5">
      <Button asChild variant="ghost" size="sm" className="border border-border">
        <Link href={PEOPLE_AND_ACCESS_PATH}>{t("cancel")}</Link>
      </Button>
      {onBack && (
        <Button variant="ghost" size="sm" onClick={onBack}>
          {t("back")}
        </Button>
      )}
      <Button size="sm" className="ml-auto" disabled={disabled} loading={loading} onClick={onClick}>
        {label}
      </Button>
    </div>
  );
}
