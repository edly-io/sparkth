// Generated from the backend permission and scope registries by `make frontend.build.api`. Do not edit.

/** Every scope name that the plugin registers. */
export const PERMISSION_SCOPES = [
  "conversation",
] as const;

/** The scope whose object is picked first, for each scope that sits under one naming an object. */
export const PERMISSION_SCOPE_PARENTS = {
  conversation: "user",
} as const;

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
