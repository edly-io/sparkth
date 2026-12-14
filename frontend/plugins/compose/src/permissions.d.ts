// Generated from the backend permission and scope registries by `make frontend.build.api`. Do not edit.

export {};

declare module "@/lib/permissions/names" {
  interface PluginPermissions {
    compose:
      | "compose.conversation.read"
      | "compose.conversation.write";
  }

  interface PluginScopes {
    compose:
      | "conversation";
  }
}
