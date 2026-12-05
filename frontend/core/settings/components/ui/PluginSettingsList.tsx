"use client";

import {
  lazy,
  Suspense,
  useEffect,
  useMemo,
  useRef,
  useState,
  useTransition,
  type FocusEvent,
  type ReactElement,
  type RefObject,
} from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/core/components/ui/Button";
import { QueryFilterBar } from "@/core/components/ui/QueryFilterBar/QueryFilterBar";
import {
  matchesWords,
  parseQuery,
  type QueryQualifier,
} from "@/core/components/ui/QueryFilterBar/queryFilter";
import { PluginErrorBoundary } from "@/core/plugins/components/layout/PluginErrorBoundary";
import { usePluginContext } from "@/core/plugins/context";
import { PLUGIN_STATUSES } from "@/core/plugins/constants";
import { displayNameOf, getPluginStatus } from "@/core/plugins/metadata";
import type { PluginState } from "@/core/plugins/types";
import { SETTINGS_ITEMS, type SettingsItem } from "@/lib/settings/slots";
import { configFieldsOf } from "@/core/settings/schema";
import { SettingsList } from "@/core/settings/components/layout/SettingsPage";
import { usePluginStatusLabels } from "@/core/settings/hooks";

interface PluginRow {
  plugin: PluginState;
  item: SettingsItem;
}

/** The qualifier key that filters by plugin status, as in `is:enabled`. */
const STATUS_KEY = "is";
/** How many rows the list shows at first, and how many more each "Load more" adds. */
const PAGE_SIZE = 10;
const ROW_SELECTOR = '[role="listitem"]';

interface RowFocus {
  containerRef: RefObject<HTMLDivElement | null>;
  recordFocus: (event: FocusEvent<HTMLDivElement>) => void;
  /** A row index to focus after the next render, as "Load more" sets for the first new row. */
  pendingIndex: RefObject<number | null>;
}

/** Moves focus to the filter bar inside `container`. */
function focusQueryBar(container: HTMLElement): void {
  container.querySelector<HTMLElement>('[role="combobox"]')?.focus();
}

/** Focuses the row at `index`, the last row when fewer exist, or the filter bar when none do. */
function focusRowOrBar(container: HTMLElement, index: number): void {
  const rows = container.querySelectorAll<HTMLElement>(ROW_SELECTOR);
  if (rows.length === 0) focusQueryBar(container);
  else rows[Math.min(index, rows.length - 1)].focus();
}

/** Whether focus has fallen out of the page, as it does when the focused element is removed. */
function isFocusLost(): boolean {
  const active = document.activeElement;
  return !active || active === document.body || !active.isConnected;
}

/**
 * Keeps keyboard focus on the list while its rows change. After "Load more" focus moves to the first new
 * row. When the focused row drops out, for example after its plugin is switched off under `is:enabled`, focus
 * moves to the row now in its place, else the previous row, else the filter bar.
 */
function useRowFocus(shownNames: string[]): RowFocus {
  const containerRef = useRef<HTMLDivElement>(null);
  const focusedRow = useRef<{ index: number; name: string } | null>(null);
  const pendingIndex = useRef<number | null>(null);
  const shownKey = shownNames.join("\n");

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    if (pendingIndex.current !== null) {
      focusRowOrBar(container, pendingIndex.current);
      pendingIndex.current = null;
      return;
    }
    const focused = focusedRow.current;
    if (focused && !shownKey.split("\n").includes(focused.name) && isFocusLost()) {
      focusRowOrBar(container, focused.index);
    }
  }, [shownKey]);

  const recordFocus = (event: FocusEvent<HTMLDivElement>) => {
    const row = event.target instanceof Element ? event.target.closest(ROW_SELECTOR) : null;
    const index = row ? [...event.currentTarget.querySelectorAll(ROW_SELECTOR)].indexOf(row) : -1;
    focusedRow.current = index >= 0 ? { index, name: shownNames[index] } : null;
  };

  return { containerRef, recordFocus, pendingIndex };
}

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

/** What the list shows with no rows: that there are no plugins, or that none match and how to show all. */
function PluginListEmpty({
  hasPlugins,
  onShowAll,
}: {
  hasPlugins: boolean;
  onShowAll: () => void;
}): ReactElement {
  const t = useTranslations("plugins");
  if (!hasPlugins) return <p className="text-muted-foreground">{t("empty")}</p>;
  return (
    <div className="space-y-3">
      <p className="text-muted-foreground">{t("filter.noMatches")}</p>
      <Button variant="outline" size="sm" onClick={onShowAll}>
        {t("filter.showAll")}
      </Button>
    </div>
  );
}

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
 *
 * A filter bar above the list narrows it by display name and by `is:enabled`, `is:disabled` or
 * `is:blocked`, and a screen reader hears how many plugins match. The list shows 10 matching rows at a
 * time, with "Load more" for the rest, and keeps keyboard focus on it as rows come and go.
 */
export function PluginSettingsList() {
  const t = useTranslations("plugins");
  const statusLabels = usePluginStatusLabels();
  const { plugins } = usePluginContext();
  const [query, setQuery] = useState("");
  const [shownCount, setShownCount] = useState(PAGE_SIZE);
  const rows = getPluginRows(plugins);
  const matching = filterPluginRows(rows, query);
  const shown = matching.slice(0, shownCount);
  const { containerRef, recordFocus, pendingIndex } = useRowFocus(
    shown.map(({ plugin }) => plugin.plugin_name),
  );
  const changeQuery = (next: string) => {
    setQuery(next);
    setShownCount(PAGE_SIZE);
  };
  const showAll = () => {
    changeQuery("");
    if (containerRef.current) focusQueryBar(containerRef.current);
  };
  const qualifiers: QueryQualifier[] = [
    {
      key: STATUS_KEY,
      description: t("filter.is"),
      values: PLUGIN_STATUSES.map((status) => ({
        value: status,
        description: statusLabels[status],
      })),
    },
  ];

  return (
    <div ref={containerRef} onFocusCapture={recordFocus} className="space-y-4">
      {rows.length > 0 && (
        <>
          <QueryFilterBar
            value={query}
            onChange={changeQuery}
            qualifiers={qualifiers}
            label={t("filter.label")}
            placeholder={t("filter.placeholder")}
            clearLabel={t("filter.clear")}
            suggestionsLabel={t("filter.suggestions")}
            resultCount={matching.length}
          />
          <p role="status" className="sr-only">
            {query.trim() ? t("filter.matches", { count: matching.length }) : ""}
          </p>
        </>
      )}
      <SettingsList empty={<PluginListEmpty hasPlugins={rows.length > 0} onShowAll={showAll} />}>
        {shown.map(({ plugin, item }) => (
          <PluginSettingsRow key={plugin.plugin_name} plugin={plugin} item={item} />
        ))}
      </SettingsList>
      {matching.length > shownCount && (
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            pendingIndex.current = shownCount;
            setShownCount(shownCount + PAGE_SIZE);
          }}
        >
          {t("loadMore")}
        </Button>
      )}
    </div>
  );
}
