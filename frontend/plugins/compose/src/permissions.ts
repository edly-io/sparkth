// Generated from the backend permission and scope registries by `make frontend.build.api`. Do not edit.

/** Every scope name that the plugin registers. */
export const PERMISSION_SCOPES = [
  "conversation",
] as const;

declare module "@/lib/permissions/names" {
  interface PluginPermissions {
    compose:
      | "compose.conversation.read"
      | "compose.conversation.write";
  }

  interface PluginScopes {
    compose: (typeof PERMISSION_SCOPES)[number];
  }
}
