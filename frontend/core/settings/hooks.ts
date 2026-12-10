import { useTranslations } from "next-intl";

import type { PluginStatus } from "@/core/plugins/metadata";

/** The label the settings page shows for each plugin status. */
export function usePluginStatusLabels(): Record<PluginStatus, string> {
  const t = useTranslations("plugins");
  return { enabled: t("enabled"), disabled: t("disabled"), blocked: t("disabledByAdmin") };
}
