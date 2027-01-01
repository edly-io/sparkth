/**
 * Declares a slot this plugin owns, unlike the other files in `slots/`, which contribute to slots
 * owned elsewhere. Other plugins reach it only through this plugin's `lib/`.
 *
 * The slot through which a plugin shows Compose's proposed call of one of its tools its own way.
 *
 * A plugin sets a `ProposedCallView` under its name. While its plugin is usable, Compose shows the view in place of the
 * generic collapsed block when the agent proposes a call of the view's tool and asks the author
 * to confirm or cancel it.
 */

import type { ComponentType } from "react";

import type { Slot } from "@/lib/slots";

/** What Compose passes to a proposed-call view. */
export interface ProposedCallViewProps {
  /** The proposed call's arguments, as the agent gave them. */
  args: Record<string, unknown>;
  /** Whether the author can still answer: the reply is the latest, finished, and not yet answered. */
  interactive: boolean;
  /** The reply's choices, in order: the first approves the call, the second cancels it. */
  options: string[];
  /** The choice the author made, once they have answered; absent until then. */
  answer?: string;
  /**
   * Sends `answer`, one of `options`, as the author's message, and resolves whether it was sent.
   * Like any send, it is refused while no AI key is selected or a reply is running, and an answer
   * sent while another is still being sent is refused.
   */
  onAnswer: (answer: string) => Promise<boolean>;
}

/** A way to show the proposed calls of one tool. */
export interface ProposedCallView {
  /** The tool whose proposed calls this view shows. */
  toolName: string;
  /** Loads the view, only when a proposed call of the tool is shown. */
  load: () => Promise<{ default: ComponentType<ProposedCallViewProps> }>;
  /** The view shows its own way to answer, so Compose hides the reply's options while the view is shown. */
  answersForItself?: boolean;
}

/** The views each plugin offers Compose for proposed calls. */
export const PROPOSED_CALL_VIEWS: Slot<ProposedCallView> = new Map();
