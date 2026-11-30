"use client";

import { useTranslations } from "next-intl";

/** The People & access tab. It only says the list of who has which role is not shown yet. */
export default function PeoplePage() {
  const t = useTranslations("permissions.people");
  return <p className="text-sm text-muted-foreground">{t("notShownYet")}</p>;
}
