"use client";

import { useTranslations } from "next-intl";

/** Marks an option that has already been added. */
export function AddedMark() {
  const t = useTranslations("permissions.assign.selection");
  return <span className="text-[13px] text-muted-foreground">{t("added")}</span>;
}
