import type { PluginDefinition } from "@/lib/plugins/types";
import { PLUGINS } from "@/lib/plugins/slots";
import type { Locale } from "@/lib/i18n/config";
import { STORYBOARD_PLUGIN_NAME } from "@/plugins/storyboard/src/constants";
// This plugin's contributions to the slots of core and of other plugins.
import "@/plugins/storyboard/src/slots/attachments";
import "@/plugins/storyboard/src/slots/proposedCalls";

// Dynamic imports so each locale becomes its own chunk and only the active one is fetched.
const messageCatalogs: Record<Locale, () => Promise<{ default: Record<string, unknown> }>> = {
  en: () => import("@/plugins/storyboard/src/i18n/en.json"),
  es: () => import("@/plugins/storyboard/src/i18n/es.json"),
  fr: () => import("@/plugins/storyboard/src/i18n/fr.json"),
};

// The plugin has no page: it only ships messages. Its display name and description are declared by
// the backend plugin and arrive via the plugins API.
export const storyboard: PluginDefinition = {
  name: STORYBOARD_PLUGIN_NAME,
  loadMessages: (locale) => messageCatalogs[locale]().then((catalog) => catalog.default),
};

PLUGINS.set(storyboard.name, storyboard);
