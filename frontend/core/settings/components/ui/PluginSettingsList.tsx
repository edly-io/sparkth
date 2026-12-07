"use client";

import { lazy, Suspense, useMemo, useState, useTransition } from "react";
import { useTranslations } from "next-intl";

import { PluginErrorBoundary } from "@/core/plugins/components/layout/PluginErrorBoundary";
import { usePluginContext } from "@/core/plugins/context";
import type { PluginState } from "@/core/plugins/types";
import { SETTINGS_ITEMS, type SettingsItem } from "@/lib/settings/slots";
import { configFieldsOf } from "@/core/settings/schema";
import { SettingsList } from "@/core/settings/components/layout/SettingsPage";

interface PluginSettingsRowProps {
  plugin: PluginState;
  item: SettingsItem;
}

/**
 * One plugin's list item: its row and, once the user first opens it, the config modal the plugin
 * supplied. The row may render anything, since the list item around it is rendered here. The row
 * offers the modal only while the plugin's backend config declares fields. The row shows it is busy
 * while the modal loads, and an error shows under the row if it fails to load.
 *
 * Opening runs in a transition inside an already mounted `Suspense`, so React keeps the page as it
 * is and reports the load as pending instead of rendering a fallback.
 */
function PluginSettingsRow({ plugin, item }: PluginSettingsRowProps) {
  const { enablePlugin, disablePlugin, updatePluginConfig, refreshPlugins } = usePluginContext();
  const [open, setOpen] = useState(false);
  const [opened, setOpened] = useState(false);
  const [configuring, startConfiguring] = useTransition();
  const ConfigModal = useMemo(
    () => (item.loadConfigModal ? lazy(item.loadConfigModal) : null),
    [item.loadConfigModal],
  );
  const ListItem = item.listItem;
  const configurable = ConfigModal !== null && configFieldsOf(plugin.config_schema).length > 0;
  const name = plugin.plugin_name;

  const configure = () =>
    startConfiguring(() => {
      setOpened(true);
      setOpen(true);
    });

  return (
    <div role="listitem">
      <ListItem
        plugin={plugin}
        onEnable={() => enablePlugin(name)}
        onDisable={() => disablePlugin(name)}
        onConfigure={configurable ? configure : undefined}
        configuring={configuring}
      />
      {ConfigModal && (
        <PluginErrorBoundary pluginName={name}>
          <Suspense fallback={null}>
            {opened && (
              <ConfigModal
                plugin={plugin}
                open={open}
                onOpenChange={setOpen}
                onSave={(config) => updatePluginConfig(name, config)}
                onRefresh={refreshPlugins}
              />
            )}
          </Suspense>
        </PluginErrorBoundary>
      )}
    </div>
  );
}

/**
 * The settings page's plugin list: the row each plugin set in `SETTINGS_ITEMS`, for every
 * plugin the API returned, in plugin-name order.
 */
export function PluginSettingsList() {
  const t = useTranslations("plugins");
  const { plugins } = usePluginContext();
  const rows = [...SETTINGS_ITEMS]
    .sort(([a], [b]) => a.localeCompare(b))
    .flatMap(([name, item]) => {
      const plugin = plugins.find((candidate) => candidate.plugin_name === name);
      return plugin ? [{ plugin, item }] : [];
    });

  return (
    <SettingsList empty={<p className="text-muted-foreground">{t("empty")}</p>}>
      {rows.map(({ plugin, item }) => (
        <PluginSettingsRow key={plugin.plugin_name} plugin={plugin} item={item} />
      ))}
    </SettingsList>
  );
}
