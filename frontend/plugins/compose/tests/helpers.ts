import {
  PROPOSED_CALL_VIEWS,
  type ProposedCallView,
} from "@/plugins/compose/src/slots/proposedCalls";

/** The plugin the tests register proposed-call views under. */
export const TEST_PLUGIN = "proposed-call-test-plugin";

/** The plugins `usePlugin` reports as usable in a test that mocks it with the mock below. */
export const usablePlugins = new Set<string>();

/** A stand-in for `@/lib/plugins/context` that reads `usablePlugins`. */
export function createPluginContextMock() {
  return {
    usePlugin: (name: string) => ({
      isUsable: usablePlugins.has(name),
      loading: false,
      config: {},
    }),
  };
}

/** The markdown of a reply that proposes a call of `tool` with `code` as its arguments. */
export function createProposedCallMarkdown(tool: string, code: string): string {
  return "```proposed-call " + tool + "\n" + code + "\n```";
}

/** Registers a view under the test plugin, which is usable, and returns it. */
export function registerProposedCallView(
  view: Partial<ProposedCallView> & { toolName: string },
): ProposedCallView {
  const registered: ProposedCallView = {
    load: async () => ({ default: () => null }),
    ...view,
  };
  PROPOSED_CALL_VIEWS.set(TEST_PLUGIN, [
    ...(PROPOSED_CALL_VIEWS.get(TEST_PLUGIN) ?? []),
    registered,
  ]);
  usablePlugins.add(TEST_PLUGIN);
  return registered;
}

/** Removes every view the test registered and makes the test plugin unusable again. */
export function clearProposedCallViews(): void {
  PROPOSED_CALL_VIEWS.delete(TEST_PLUGIN);
  usablePlugins.delete(TEST_PLUGIN);
}
