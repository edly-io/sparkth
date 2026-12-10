import { PluginDefinition } from "@/lib/plugins/types";
import { PLUGINS } from "@/lib/plugins/slots";
import type { Locale } from "@/lib/i18n/config";
import { SLACK_PLUGIN_NAME } from "@/plugins/slack/src/constants";
// This plugin's contributions to core's slots.
import "@/plugins/slack/src/slots/icons";
import "@/plugins/slack/src/slots/settings";

// Dynamic imports so each locale becomes its own chunk and only the active one is fetched.
const messageCatalogs: Record<Locale, () => Promise<{ default: Record<string, unknown> }>> = {
  en: () => import("@/plugins/slack/src/i18n/en.json"),
  es: () => import("@/plugins/slack/src/i18n/es.json"),
  fr: () => import("@/plugins/slack/src/i18n/fr.json"),
};

export const slack: PluginDefinition = {
  name: SLACK_PLUGIN_NAME,
  loadComponent: () => import("@/plugins/slack/src/pages/Slack"),
  loadMessages: (locale) => messageCatalogs[locale]().then((catalog) => catalog.default),
};

PLUGINS.set(slack.name, slack);
