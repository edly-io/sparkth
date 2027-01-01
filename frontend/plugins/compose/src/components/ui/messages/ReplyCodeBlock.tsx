import { createContext, lazy, Suspense, useContext, useLayoutEffect } from "react";
import type { ComponentProps, ComponentType, ReactNode } from "react";
import type { ExtraProps } from "react-markdown";

import { usePlugin } from "@/lib/plugins/context";
import { slotItems } from "@/lib/slots";
import { ProposedCallErrorBoundary } from "@/plugins/compose/src/components/ui/messages/ProposedCallErrorBoundary";
import {
  PROPOSED_CALL_VIEWS,
  type ProposedCallView,
  type ProposedCallViewProps,
} from "@/plugins/compose/src/slots/proposedCalls";

const PROPOSED_CALL_LANGUAGE = "language-proposed-call";
const PROPOSED_CALL_FENCE = /^```proposed-call[ \t]+(\S+)/m;

/** What a proposed-call view needs from the reply it is in, besides its arguments. */
export interface ProposedCallAnswer extends Omit<ProposedCallViewProps, "args"> {
  /** Told whether a view is on screen in place of the generic block, so the reply can hide its options. */
  onViewShown: (shown: boolean) => void;
}

/** What the reply of a proposed call gives its view. */
export const ProposedCallAnswerContext = createContext<ProposedCallAnswer | null>(null);

const viewComponents = new WeakMap<ProposedCallView, ComponentType<ProposedCallViewProps>>();

function getProposedCallEntry(
  toolName: string,
): [plugin: string, view: ProposedCallView] | undefined {
  return slotItems(PROPOSED_CALL_VIEWS).find(([, view]) => view.toolName === toolName);
}

/**
 * The view that shows the proposed calls of a tool, while the plugin that offers it is usable.
 *
 * @param toolName The tool the agent proposed to call.
 * @returns The first view a plugin offers for the tool, or undefined when none does or its plugin is off.
 */
export function useProposedCallView(toolName: string): ProposedCallView | undefined {
  const entry = getProposedCallEntry(toolName);
  const { isUsable } = usePlugin(entry?.[0] ?? "");
  return isUsable ? entry?.[1] : undefined;
}

/**
 * The tool of the first proposed call in a reply.
 *
 * @param markdown The reply's text.
 * @returns The tool of the first proposed call, or null when the reply proposes none.
 */
export function getProposedCallToolOrNone(markdown: string): string | null {
  return PROPOSED_CALL_FENCE.exec(markdown)?.[1] ?? null;
}

function getViewComponent(view: ProposedCallView) {
  let component = viewComponents.get(view);
  if (!component) {
    component = lazy(view.load);
    viewComponents.set(view, component);
  }
  return component;
}

function parseArgsOrNone(code: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(code);
    return typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

/**
 * Tells the reply a view is on screen for as long as this is mounted. It reports before the browser
 * paints, so the reply never shows its options beside a view that answers for itself.
 */
function ViewShownMarker({ onViewShown }: { onViewShown: (shown: boolean) => void }) {
  useLayoutEffect(() => {
    onViewShown(true);
    return () => onViewShown(false);
  }, [onViewShown]);
  return null;
}

interface ProposedCallBlockProps {
  toolName: string;
  args: Record<string, unknown>;
  answer: ProposedCallAnswer;
  /** The generic block, shown when the tool has no usable view and while or if its view fails. */
  collapsed: ReactNode;
}

/** A proposed call shown by the view of its tool, or by `collapsed` when there is none to show. */
function ProposedCallBlock({ toolName, args, answer, collapsed }: ProposedCallBlockProps) {
  const view = useProposedCallView(toolName);
  if (!view) return collapsed;
  const View = getViewComponent(view);
  const { onViewShown, ...viewProps } = answer;
  return (
    <ProposedCallErrorBoundary fallback={collapsed}>
      <Suspense fallback={collapsed}>
        <View args={args} {...viewProps} />
        <ViewShownMarker onViewShown={onViewShown} />
      </Suspense>
    </ProposedCallErrorBoundary>
  );
}

/**
 * A code block of a reply.
 *
 * A block tagged as a proposed call is shown by the view of its tool when one exists and the block
 * holds a JSON object; otherwise it is collapsed under the name of its tool, which follows the
 * tag. Any other block is shown as it is.
 */
export function ReplyCodeBlock({ node, children, ...props }: ComponentProps<"pre"> & ExtraProps) {
  const answer = useContext(ProposedCallAnswerContext);
  const code = node?.children[0];
  const classNames = code?.type === "element" ? code.properties.className : undefined;
  if (
    code?.type !== "element" ||
    !Array.isArray(classNames) ||
    !classNames.includes(PROPOSED_CALL_LANGUAGE)
  ) {
    return <pre {...props}>{children}</pre>;
  }
  const toolName = code.data?.meta ?? "";
  const args = parseArgsOrNone(
    code.children.map((child) => (child.type === "text" ? child.value : "")).join(""),
  );
  const collapsed = (
    <details className="group my-3 overflow-hidden rounded-md border border-neutral-200 dark:border-neutral-700">
      <summary className="cursor-pointer bg-neutral-100 px-3 py-1.5 font-mono text-xs font-semibold text-neutral-700 group-open:border-b group-open:border-neutral-200 dark:bg-neutral-800 dark:text-neutral-200 dark:group-open:border-neutral-700">
        {toolName}
      </summary>
      <pre
        {...props}
        className="m-0 bg-neutral-50 px-3 py-2 text-sm whitespace-pre-wrap break-all dark:bg-neutral-900"
      >
        {children}
      </pre>
    </details>
  );
  if (!args || !answer) return collapsed;
  return (
    <ProposedCallBlock toolName={toolName} args={args} answer={answer} collapsed={collapsed} />
  );
}
