import type { ComponentType } from "react";
import { Key, Puzzle } from "lucide-react";

/** A sidebar link to a page inside the app. */
export interface SidebarLinkSpec {
  key: string; // stable id
  label: string;
  icon: ComponentType<{ className?: string }>;
  route: string; // href suffix: `${basePath}/${route}`
  activeKey?: string; // isActiveRoute() key; defaults to `route`
}

/** The headings the sidebar groups its links under, in the order it shows them. */
export const SIDEBAR_CATEGORIES = [
  { key: "configuration", label: "Configuration" },
  { key: "administration", label: "Administration" },
  { key: "plugins", label: "Plugins" },
] as const;

/** The id of one sidebar category. */
export type SidebarCategoryKey = (typeof SIDEBAR_CATEGORIES)[number]["key"];

/** The links every user sees under Configuration. */
export const CONFIGURATION_LINKS: SidebarLinkSpec[] = [
  { key: "settings", label: "Settings", icon: Puzzle, route: "settings" },
  { key: "ai-keys", label: "AI Keys", icon: Key, route: "llm/configure", activeKey: "llm" },
];
