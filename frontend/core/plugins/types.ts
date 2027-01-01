import { ComponentType } from "react";
import type { Schema } from "@/lib/api";
import type { Locale } from "@/lib/i18n/config";

// ============================================================================
// Plugin Configuration Types
// ============================================================================

/**
 * A plugin's stored configuration values.
 *
 * The fields themselves are declared by the backend config class and reach the
 * frontend as the JSON schema on {@link PluginState}; `core/settings/schema.ts`
 * turns that into the settings form.
 */
export interface PluginConfig {
  [key: string]: unknown;
}

// ============================================================================
// Plugin Hooks & Context Types
// ============================================================================

/**
 * Context provided to plugin components
 */
export interface PluginContext {
  config: PluginConfig;
  token: string | null;
  updateConfig: (config: Partial<PluginConfig>) => Promise<void>;
  callApi: <T = unknown>(endpoint: string, options?: RequestInit) => Promise<T>;
}

/**
 * Props passed to the main plugin component
 */
export interface PluginComponentProps {
  config: PluginConfig;
  context?: PluginContext;
}

// ============================================================================
// Plugin Definition Types
// ============================================================================

/**
 * Complete plugin definition.
 *
 * Holds only what the frontend alone can own: the plugin name and the
 * loaders of its page and messages. Display name, description, icon, and sidebar config are
 * declared by the backend plugin and arrive on {@link PluginState} via
 * the plugins API (`display`, `sidebar`, `has_frontend`).
 */
export interface PluginDefinition {
  /** Plugin name, must match the backend plugin's declared name */
  name: string;

  /**
   * Loads the plugin's page. Leave it out for a plugin with no page, e.g. one that only contributes to slots
   * or ships messages.
   * @returns Promise resolving to the component module
   */
  loadComponent?: () => Promise<{
    default: ComponentType<PluginComponentProps>;
  }>;

  /**
   * Optional: Lazy load the plugin's message catalog for a locale.
   *
   * A plugin owns its catalogs: the files live in the plugin's own folder and
   * the returned object must be scoped to a single top-level namespace equal to
   * the plugin name. Every registered plugin's catalog is merged into the core
   * one at load time.
   */
  loadMessages?: (locale: Locale) => Promise<Record<string, unknown>>;

  /**
   * Optional initialization function called when plugin is loaded
   */
  onInit?: (context: PluginContext) => void | Promise<void>;

  /**
   * Optional cleanup function called when plugin is unloaded
   */
  onDestroy?: () => void | Promise<void>;
}

// ============================================================================
// Plugin State Types
// ============================================================================

/**
 * Plugin state from the API, sourced from the generated schema so the shape
 * cannot drift from the backend response.
 *
 * `display`, `sidebar`, and `has_frontend` carry the read-only metadata the
 * backend plugin declared through the frontend hooks.
 */
export type PluginState = Schema<"PluginResponse">;
