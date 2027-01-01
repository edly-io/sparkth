import { useCallback, useRef, useState } from "react";
import { requestConversationTurnStream, stopTurn } from "@/plugins/compose/src/client";
import { getReplySections, getStreamedReplySections } from "@/plugins/compose/src/contextSections";
import {
  type ApiMessage,
  ChatMessage,
  PlanSnapshot,
  StreamStatusEvent,
  TextAttachment,
  FileUsage,
  ToolCall,
} from "@/plugins/compose/src/types";

interface SendPayload {
  message: string;
  attachments: TextAttachment[];
  documentIds?: number[];
}

interface UseChatStreamOptions {
  token: string | null;
  llmConfigId: number | undefined;
  modelOverride?: string | null;
  conversationId: string | null;
  setMessages: (updater: ChatMessage[] | ((prev: ChatMessage[]) => ChatMessage[])) => void;
  onNewConversation: (id: string) => void;
}

/** How long a section added to the context shows as scanning before it shows as confirmed. */
const SECTION_SCANNING_MS = 600;

function applyStatusEvent(
  event: StreamStatusEvent,
  assistantId: string,
  setMessages: UseChatStreamOptions["setMessages"],
) {
  const update = (change: (msg: ChatMessage) => ChatMessage) =>
    setMessages((prev) => prev.map((msg) => (msg.id === assistantId ? change(msg) : msg)));

  switch (event.status) {
    case "context_updated": {
      const sections = getReplySections(event) ?? [];
      setMessages((prev) => {
        const earlierSections = prev.flatMap((msg) =>
          msg.id === assistantId ? [] : (msg.contextSections ?? []),
        );
        return prev.map((msg) =>
          msg.id === assistantId
            ? {
                ...msg,
                statusPhase: undefined,
                contextSections: getStreamedReplySections(
                  sections,
                  msg.contextSections ?? [],
                  earlierSections,
                ),
              }
            : msg,
        );
      });
      setTimeout(
        () =>
          update((msg) => ({
            ...msg,
            contextSections: msg.contextSections?.map((s) => ({ ...s, state: "confirmed" })),
          })),
        SECTION_SCANNING_MS,
      );
      break;
    }
    case "generating": {
      const { status } = event;
      update((msg) => ({ ...msg, statusPhase: status }));
      break;
    }
    case "step": {
      const stepLabel = event.step_status;
      update((msg) => ({ ...msg, stepLabel }));
      break;
    }
    case "plan": {
      const { plan } = event;
      update((msg) => ({ ...msg, plan }));
      break;
    }
    case "tool_call": {
      const { tool_name: toolName, tool_status: toolStatus } = event;
      update((msg) => {
        const existing = msg.toolCalls ?? [];
        if (toolStatus === "running") {
          return { ...msg, toolCalls: [...existing, { name: toolName, status: "running" }] };
        }
        // TODO: tool_end events are matched by name alone; if the same tool is
        // called in parallel, the first running entry wins regardless of which
        // invocation actually finished. Fix by tracking a unique call ID instead.
        let marked = false;
        const updated = existing.map((t) => {
          if (!marked && t.name === toolName && t.status === "running") {
            marked = true;
            return { ...t, status: toolStatus };
          }
          return t;
        });
        return { ...msg, toolCalls: updated };
      });
      break;
    }
    default:
      // A status the API does not declare is ignored; one it declares must be handled above.
      event satisfies never;
  }
}

const STREAM_STORAGE_KEY = (conversationId: string) => `chat_stream:${conversationId}`;
const STREAM_STORAGE_TTL_MS = 5 * 60 * 1000; // 5 minutes
// Stay safely under the typical 5 MB sessionStorage limit. Writes are skipped
// once the payload exceeds this — recovery degrades gracefully for very long
// responses rather than throwing QuotaExceededError silently.
const STREAM_STORAGE_MAX_BYTES = 4 * 1024 * 1024;

function saveStreamProgress(conversationId: string | null, content: string): void {
  if (!conversationId) return;
  try {
    const payload = JSON.stringify({ content, timestamp: Date.now() });
    if (payload.length > STREAM_STORAGE_MAX_BYTES) return;
    sessionStorage.setItem(STREAM_STORAGE_KEY(conversationId), payload);
  } catch {
    // sessionStorage unavailable (private browsing) — silently ignore
  }
}

export function clearStreamProgress(conversationId: string | null): void {
  if (!conversationId) return;
  try {
    sessionStorage.removeItem(STREAM_STORAGE_KEY(conversationId));
  } catch {
    // ignore
  }
}

/** Id of the placeholder holding the text a reply had written before a refresh. */
export const RESTORED_STREAM_ID = "restored-stream";

// Synthetic message IDs injected by useConversation when a response is pending after refresh.
// handleSend strips these before starting a new stream so polling and streaming don't conflict.
export const RECOVERY_PLACEHOLDER_IDS = new Set([RESTORED_STREAM_ID, "pending-response"]);

export interface StreamProgressData {
  content: string;
}

export function getRestoredStreamData(conversationId: string): StreamProgressData | null {
  try {
    const raw = sessionStorage.getItem(STREAM_STORAGE_KEY(conversationId));
    if (!raw) return null;
    const { content, timestamp } = JSON.parse(raw) as { content: string; timestamp: number };
    if (Date.now() - timestamp > STREAM_STORAGE_TTL_MS) return null;
    if (!content) return null;
    return { content };
  } catch {
    return null;
  }
}

async function readStream(
  body: ReadableStream<Uint8Array>,
  assistantId: string,
  conversationId: string | null,
  setMessages: UseChatStreamOptions["setMessages"],
  onFail: (text: string) => void,
) {
  const reader = body.getReader();
  const decoder = new TextDecoder("utf-8");
  let assistantText = "";
  let buffer = "";
  let newConversationId: string | null = null;
  let hasError = false;
  let doneContextSections: ChatMessage["contextSections"];
  let doneToolCalls: ToolCall[] | null = null;
  let donePrunedFileUsages: FileUsage[] | null = null;
  let doneStopped = false;
  let finalPlan: PlanSnapshot | null = null;
  let lastSaveTime = 0;
  const SAVE_INTERVAL_MS = 500;

  outer: while (true) {
    const { value, done } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() || "";

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed.startsWith("data:")) continue;
      const payload = trimmed.replace(/^data:\s*/, "");
      if (!payload) continue;

      try {
        const parsed = JSON.parse(payload);

        if (parsed.error !== undefined) {
          onFail(parsed.error || "An error occurred.");
          hasError = true;
          break outer;
        }

        if (parsed.status) {
          applyStatusEvent(parsed as StreamStatusEvent, assistantId, setMessages);
          continue;
        }

        if (parsed.token) {
          assistantText += parsed.token;
          const now = Date.now();
          if (now - lastSaveTime >= SAVE_INTERVAL_MS) {
            saveStreamProgress(conversationId, assistantText);
            lastSaveTime = now;
          }
          setMessages((prev) =>
            prev.map((msg) =>
              msg.id === assistantId
                ? {
                    ...msg,
                    streamedContent: assistantText,
                    statusPhase: undefined,
                  }
                : msg,
            ),
          );
        }

        if (parsed.done) {
          if (parsed.conversation_id) newConversationId = String(parsed.conversation_id);
          if (parsed.content) assistantText = parsed.content;
          const sections = getReplySections((parsed.message ?? {}) as Partial<ApiMessage>);
          if (sections?.length) doneContextSections = sections;
          const toolCallsFromDone = (parsed.message as Record<string, unknown> | undefined)
            ?.tool_calls;
          if (Array.isArray(toolCallsFromDone) && toolCallsFromDone.length > 0) {
            doneToolCalls = toolCallsFromDone as ToolCall[];
          }
          finalPlan = ((parsed.message as Record<string, unknown> | undefined)?.plan ??
            null) as PlanSnapshot | null;
          const prunedFileUsages = (parsed.message as Record<string, unknown> | undefined)
            ?.pruned_file_usages;
          if (Array.isArray(prunedFileUsages) && prunedFileUsages.length > 0) {
            donePrunedFileUsages = prunedFileUsages as FileUsage[];
          }
          doneStopped = parsed.stopped === true;
          break outer;
        }
      } catch {
        console.error("Failed to parse SSE payload:", payload);
      }
    }
  }

  // Final flush: write all accumulated tokens before returning so a refresh in
  // the narrow gap between stream-end and DB commit still recovers the full text.
  // It is cleared once the stored reply lands or the next message is sent.
  saveStreamProgress(conversationId, assistantText);

  return {
    assistantText,
    newConversationId,
    hasError,
    doneContextSections,
    doneToolCalls,
    donePrunedFileUsages,
    doneStopped,
    finalPlan,
  };
}

/**
 * Sends a message and streams the reply into the conversation.
 *
 * One turn runs per conversation at a time: `handleSend` does nothing while `isTurnLive()` is
 * true, which it is from the moment a send starts until its reply ends. A turn in another
 * conversation does not block this one.
 */
export function useChatStream({
  token,
  llmConfigId,
  modelOverride,
  conversationId,
  setMessages,
  onNewConversation,
}: UseChatStreamOptions) {
  // The backend only notices a stop between provider events, so the button has to say it heard.
  const [isStopping, setIsStopping] = useState(false);
  // A ref, not state: sends fired before the next render must all see the turn that just started.
  const liveTurnRef = useRef<{ turnId: string; conversationId: string | null } | null>(null);

  const isTurnLive = useCallback(
    () => liveTurnRef.current !== null && liveTurnRef.current.conversationId === conversationId,
    [conversationId],
  );

  // A failure after text was written keeps that text as a reply of its own and shows the error
  // after it, as the server stores them.
  const failAssistantMessage = useCallback(
    (id: string, errorText: string) => {
      setMessages((prev) =>
        prev.flatMap((msg) => {
          if (msg.id !== id) return [msg];
          const ended = {
            ...msg,
            streamedContent: undefined,
            isTyping: false,
            isPending: false,
            statusPhase: undefined,
            stepLabel: undefined,
            toolCalls: msg.toolCalls?.map((tool) =>
              tool.status === "running" ? { ...tool, status: "done" as const } : tool,
            ),
          };
          if (!msg.streamedContent) return [{ ...ended, content: errorText, isError: true }];
          return [
            { ...ended, content: msg.streamedContent },
            { id: `${id}-error`, role: "assistant" as const, content: errorText, isError: true },
          ];
        }),
      );
    },
    [setMessages],
  );

  const handleSend = useCallback(
    async ({ message, attachments, documentIds }: SendPayload) => {
      if (isTurnLive()) return;
      const turnId = crypto.randomUUID();
      liveTurnRef.current = { turnId, conversationId };
      setIsStopping(false);

      // Strip recovery placeholders before starting a fresh stream — prevents the
      // post-refresh polling from conflicting with a new, live stream.
      setMessages((prev) => prev.filter((m) => !RECOVERY_PLACEHOLDER_IDS.has(m.id)));
      // An earlier reply's saved text must not come back under this one after a refresh.
      clearStreamProgress(conversationId);

      const userMessage: ChatMessage = {
        id: crypto.randomUUID(),
        role: "user",
        content: message,
        attachments,
      };
      setMessages((prev) => [...prev, userMessage]);

      // A file goes to the server once, with this message; the server keeps it for the later ones.
      const files = attachments.flatMap(({ name, text, size }) =>
        text === undefined ? [] : [{ name, text, size }],
      );
      const assistantId = crypto.randomUUID();

      setMessages((prev) => [
        ...prev,
        {
          id: assistantId,
          role: "assistant",
          content: "",
          streamedContent: "",
          isTyping: true,
        },
      ]);

      try {
        const res = await requestConversationTurnStream(token, conversationId, {
          // Callers run the AI-key guard first; if it is still undefined, the backend 422s and
          // the catch below surfaces its message.
          llm_config_id: llmConfigId as number,
          ...(modelOverride && { model_override: modelOverride }),
          messages: [{ role: "user", content: message }],
          ...(files.length > 0 && { files }),
          stream: true,
          temperature: 0.7,
          turn_id: turnId,
          // Tells the server which zone to read a date without one in.
          time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
          ...(documentIds && documentIds.length > 0 && { document_ids: documentIds }),
        });

        if (!res.body) {
          failAssistantMessage(assistantId, "No response body received.");
          return;
        }

        const {
          assistantText,
          newConversationId,
          hasError,
          doneContextSections,
          doneToolCalls,
          donePrunedFileUsages,
          doneStopped,
          finalPlan,
        } = await readStream(res.body, assistantId, conversationId, setMessages, (text) =>
          failAssistantMessage(assistantId, text),
        );

        if (!hasError) {
          setMessages((prev) =>
            prev.map((msg) =>
              msg.id === assistantId
                ? {
                    ...msg,
                    content: assistantText,
                    streamedContent: undefined,
                    isTyping: false,
                    statusPhase: undefined,
                    stepLabel: undefined,
                    ...(finalPlan && { plan: finalPlan }),
                    ...(doneContextSections && { contextSections: doneContextSections }),
                    ...(doneToolCalls && { toolCalls: doneToolCalls }),
                    ...(donePrunedFileUsages && { prunedFileUsages: donePrunedFileUsages }),
                    ...(doneStopped && { stopped: true }),
                  }
                : msg,
            ),
          );

          if (!conversationId && newConversationId) {
            onNewConversation(newConversationId);
          }
        }
      } catch (err) {
        // A refresh cuts the stream and lands here too, so the saved text stays for the reload.
        // ApiRequestError extends Error, so its message — the API's own text — flows straight
        // through; the guard now catches the no-key case before a request is ever made.
        const errorMsg = err instanceof Error ? err.message : "Something went wrong.";
        failAssistantMessage(assistantId, errorMsg);
      } finally {
        // A turn started since, in another conversation, stays live.
        if (liveTurnRef.current?.turnId === turnId) {
          liveTurnRef.current = null;
          setIsStopping(false);
        }
      }
    },
    [
      token,
      llmConfigId,
      modelOverride,
      conversationId,
      setMessages,
      isTurnLive,
      failAssistantMessage,
      onNewConversation,
    ],
  );

  const stopGeneration = useCallback(async () => {
    const turnId = liveTurnRef.current?.turnId;
    if (!turnId) return;
    setIsStopping(true);
    await stopTurn(token, turnId).catch((err) => console.error("Failed to stop chat turn:", err));
  }, [token]);

  return { handleSend, stopGeneration, isStopping, isTurnLive };
}
