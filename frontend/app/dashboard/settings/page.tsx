"use client";

import { useTranslations } from "next-intl";
import { PluginSettingsList } from "@/core/settings/components/ui/PluginSettingsList";
import { SettingsPage } from "@/core/settings/components/layout/SettingsPage";
import { usePluginContext } from "@/core/plugins/context";

export default function PluginsSettings() {
  const t = useTranslations("plugins");
  const { plugins, loading, error } = usePluginContext();

  return (
    <SettingsPage
      title={t("title")}
      subtitle={t("subtitle")}
      // Only the first load shows the spinner; a refresh after a toggle keeps the list and its state.
      loading={loading && plugins.length === 0}
      loadingLabel={t("loading")}
      error={error ? t("loadError", { error }) : null}
    >
      <PluginSettingsList />
    </SettingsPage>
  );
}
