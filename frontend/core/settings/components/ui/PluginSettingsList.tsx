"use client";

import { lazy, Suspense, useMemo, useState, useTransition } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/core/components/ui/Button";
import { QueryFilterBar } from "@/core/components/ui/QueryFilterBar";
import { matchesWords, parseQuery, type QueryQualifier } from "@/core/components/ui/queryFilter";
import { PluginErrorBoundary } from "@/core/plugins/components/layout/PluginErrorBoundary";
import { usePluginContext } from "@/core/plugins/context";
import { displayNameOf, getPluginStatus, type PluginStatus } from "@/core/plugins/metadata";
import type { PluginState } from "@/core/plugins/types";
import { SETTINGS_ITEMS, type SettingsItem } from "@/lib/settings/slots";
import { configFieldsOf } from "@/core/settings/schema";
import { SettingsList } from "@/core/settings/components/layout/SettingsPage";
import { usePluginStatusLabels } from "@/core/settings/components/ui/SettingsListItem";

interface PluginRow {
  plugin: PluginState;
  item: SettingsItem;
}

/** The qualifier key that filters by plugin status, as in `is:enabled`. */
const STATUS_KEY = "is";
const STATUSES: PluginStatus[] = ["enabled", "disabled", "blocked"];

/** The row each plugin set in `SETTINGS_ITEMS`, for every plugin the API returned, in plugin-name order. */
function getPluginRows(plugins: PluginState[]): PluginRow[] {
  return [...SETTINGS_ITEMS]
    .sort(([a], [b]) => a.localeCompare(b))
    .flatMap(([name, item]) => {
      const plugin = plugins.find((candidate) => candidate.plugin_name === name);
      return plugin ? [{ plugin, item }] : [];
    });
}

/** The rows whose display name holds every free word of the query and whose status it allows. */
function filterPluginRows(rows: PluginRow[], query: string): PluginRow[] {
  const { words, filters } = parseQuery(query, [STATUS_KEY]);
  const statuses = filters.get(STATUS_KEY);
  return rows.filter(
    ({ plugin }) =>
      matchesWords(displayNameOf(plugin), words) &&
      (!statuses || statuses.has(getPluginStatus(plugin))),
  );
}

interface PluginSettingsRowProps {
  plugin: PluginState;
  item: SettingsItem;
}

/**
 * One plugin's row and, once the user first opens it, the config modal the plugin supplied. The row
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
    <>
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
    </>
  );
}

/**
 * The settings page's plugin list: the row each plugin set in `SETTINGS_ITEMS`, for every
 * plugin the API returned, in plugin-name order.
 *
 * A filter bar above the list narrows it by display name and by `is:enabled`, `is:disabled` or
 * `is:blocked`, and a screen reader hears how many plugins match.
 */
export function PluginSettingsList() {
  const t = useTranslations("plugins");
  const statusLabels = usePluginStatusLabels();
  const { plugins } = usePluginContext();
  const [query, setQuery] = useState("");
  const rows = getPluginRows(plugins);
  const matching = filterPluginRows(rows, query);
  const qualifiers: QueryQualifier[] = [
    {
      key: STATUS_KEY,
      description: t("filter.is"),
      values: STATUSES.map((status) => ({ value: status, description: statusLabels[status] })),
    },
  ];

  const empty =
    rows.length === 0 ? (
      <p className="text-muted-foreground">{t("empty")}</p>
    ) : (
      <div className="space-y-3">
        <p className="text-muted-foreground">{t("filter.noMatches")}</p>
        <Button variant="outline" size="sm" onClick={() => setQuery("")}>
          {t("filter.showAll")}
        </Button>
      </div>
    );

  return (
    <div className="space-y-4">
      {rows.length > 0 && (
        <>
          <QueryFilterBar
            value={query}
            onChange={setQuery}
            qualifiers={qualifiers}
            label={t("filter.label")}
            placeholder={t("filter.placeholder")}
            clearLabel={t("filter.clear")}
            suggestionsLabel={t("filter.suggestions")}
          />
          <p role="status" className="sr-only">
            {query.trim() ? t("filter.matches", { count: matching.length }) : ""}
          </p>
        </>
      )}
      <SettingsList empty={empty}>
        {matching.map(({ plugin, item }) => (
          <PluginSettingsRow key={plugin.plugin_name} plugin={plugin} item={item} />
        ))}
      </SettingsList>
    </div>
  );
}
