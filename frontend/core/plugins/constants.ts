/**
 * Where a plugin can stand for the user: switched off system-wide (`blocked`), whatever the user's own switch
 * says; else on or off by the user's own switch.
 */
export const PLUGIN_STATUSES = ["enabled", "disabled", "blocked"] as const;
