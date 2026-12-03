"use client";

import { useCallback, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { ChatHeader } from "@/plugins/compose/src/components/ui/ChatHeader";
import { ChatMessages } from "@/plugins/compose/src/components/ui/messages/ChatMessages";
import { ChatInput } from "@/plugins/compose/src/components/ui/input/ChatInput";
import { appendLine, replaceLine } from "@/plugins/compose/src/components/ui/messages/optionsBlock";
import {
  AiKeyProblem,
  type ConversationLoadError,
  TextAttachment,
} from "@/plugins/compose/src/types";
import { useAuth } from "@/lib/auth/hooks";
import { attachDocument } from "@/plugins/compose/src/client";
import { fetchLLMConfigs } from "@/lib/llm/client";
import { usePlugin } from "@/lib/plugins/context";
import { Alert } from "@/lib/components/ui/Alert";
import { Button } from "@/lib/components/ui/Button";
import { NotFound } from "@/lib/components/layout/NotFound";
import { useConversation } from "@/plugins/compose/src/hooks/useConversation";
import { useChatStream } from "@/plugins/compose/src/hooks/useChatStream";
import { pluginPath } from "@/lib/plugins/routes";
import { COMPOSE_PLUGIN_NAME } from "@/plugins/compose/src/constants";

// Only reached when no key is selected, so a correctly configured author never pays for it.
async function readAiKeyProblem(token: string): Promise<AiKeyProblem> {
  try {
    const { total } = await fetchLLMConfigs(token);
    return total > 0 ? "not-selected" : "no-key";
  } catch (err) {
    // An unknown account is not an empty one; the gentler message is the honest one.
    console.error("Failed to read the AI keys on this account:", err);
    return "not-selected";
  }
}

// Takes the chat's place when it fails to load, so there is no message box to type into.
function ConversationLoadFailed({ loadError }: { loadError: ConversationLoadError }) {
  const t = useTranslations("compose");
  if (loadError === "failed") {
    return (
      <div className="px-4 pt-4">
        <Alert severity="error" title={t("chatLoadFailedTitle")}>
          {t("chatLoadFailedMessage")}
        </Alert>
      </div>
    );
  }
  return (
    <div className="flex flex-1 min-h-0 items-center justify-center p-6">
      <div className="w-full max-w-md">
        <NotFound
          title={t("chatNotFoundTitle")}
          message={t("chatNotFoundMessage")}
          action={
            <Button asChild variant="primary">
              <Link href={pluginPath(COMPOSE_PLUGIN_NAME)}>{t("historyNewChat")}</Link>
            </Button>
          }
        />
      </div>
    </div>
  );
}

export default function ChatInterfaceInner({ conversationId }: { conversationId: string | null }) {
  const { token } = useAuth();
  const { config: composeConfig } = usePlugin(COMPOSE_PLUGIN_NAME);
  const t = useTranslations("compose");

  const rawId = composeConfig?.llm_config_id;
  const llmConfigId = rawId != null ? Number(rawId) : undefined;
  const modelOverride =
    (composeConfig?.llm_model_override as string | null | undefined) ?? undefined;
  const router = useRouter();
  const [aiKeyProblem, setAiKeyProblem] = useState<AiKeyProblem | null>(null);
  const inFlightCheckRef = useRef<Promise<AiKeyProblem | null> | null>(null);
  const currentConversation = useRef({ id: conversationId, generation: 0 });
  if (currentConversation.current.id !== conversationId) {
    currentConversation.current = {
      id: conversationId,
      generation: currentConversation.current.generation + 1,
    };
  }

  // A concurrent second send shares this in-flight check instead of starting its own —
  // otherwise both could observe "ready" from a config that just landed and both dispatch.
  const checkAiKeyReady = useCallback((): Promise<AiKeyProblem | null> => {
    if (llmConfigId != null || !token) {
      setAiKeyProblem(null);
      return Promise.resolve(null);
    }
    if (inFlightCheckRef.current) return inFlightCheckRef.current;
    const pending = readAiKeyProblem(token).finally(() => {
      inFlightCheckRef.current = null;
    });
    inFlightCheckRef.current = pending;
    return pending;
  }, [llmConfigId, token]);

  const {
    loading: loadingHistory,
    messages,
    loadError,
    error,
    setError,
    inputMessage,
    setInputMessage,
    inputAttachments,
    setInputAttachments,
    setMessages,
    clearError,
    skipNextLoadRef,
  } = useConversation(conversationId, token);

  const onNewConversation = useCallback(
    (id: string) => {
      skipNextLoadRef.current = true;
      router.replace(`${pluginPath(COMPOSE_PLUGIN_NAME)}?id=${id}`);
      // Sync any drive files that were selected before the conversation existed
      for (const att of inputAttachments) {
        if (att.documentId !== undefined) {
          attachDocument(token, id, att.documentId).catch((err) => {
            console.warn("Failed to persist drive file attachment on new conversation:", err);
            setError(
              `Failed to attach "${att.name}". It may not be available for this conversation.`,
            );
          });
        }
      }
    },
    [skipNextLoadRef, router, inputAttachments, token, setError],
  );

  const { handleSend, stopGeneration, isStopping, isTurnLive } = useChatStream({
    token,
    llmConfigId,
    modelOverride,
    conversationId,
    setMessages,
    onNewConversation,
  });

  // Every send path runs through this, and it resolves false when it refuses the send.
  // A refused send keeps the typed message, so a send while a reply is running loses nothing.
  const sendIfAiKeyReady = useCallback(
    async (dispatch: () => Promise<boolean>): Promise<boolean> => {
      const sendGeneration = currentConversation.current.generation;
      const problem = await checkAiKeyReady();
      if (currentConversation.current.generation !== sendGeneration) return false;
      if (problem) {
        setAiKeyProblem(problem);
        return false;
      }
      if (isTurnLive()) return false;
      return dispatch();
    },
    [checkAiKeyReady, isTurnLive],
  );

  const handleGuardedSend = useCallback(
    (payload: { message: string; attachments: TextAttachment[]; documentIds?: number[] }) => {
      const sendGeneration = currentConversation.current.generation;
      return sendIfAiKeyReady(
        () =>
          new Promise<boolean>((resolve) => {
            setError(null);
            void handleSend(payload, (accepted, reason) => {
              if (reason && currentConversation.current.generation === sendGeneration)
                setError(reason);
              resolve(accepted);
            }).catch((err: unknown) => {
              if (currentConversation.current.generation === sendGeneration)
                setError(err instanceof Error ? err.message : "Something went wrong.");
              resolve(false);
            });
          }),
      );
    },
    [sendIfAiKeyReady, handleSend, setError],
  );

  const handleOptionCheck = useCallback(
    (option: string, previous?: string) =>
      setInputMessage((prev) =>
        previous === undefined ? appendLine(prev, option) : replaceLine(prev, previous, option),
      ),
    [setInputMessage],
  );

  const isStreaming = messages.some((m) => m.isTyping === true);

  if (loadError) {
    return (
      <div className="flex flex-col h-full bg-background transition-colors">
        <ChatHeader />
        <ConversationLoadFailed loadError={loadError} />
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full bg-background transition-colors">
      <ChatHeader />
      {error && (
        <div className="px-4 pt-4">
          <Alert severity="error" title="Something went wrong" onClose={clearError}>
            {error}
          </Alert>
        </div>
      )}

      {aiKeyProblem && (
        <div className="px-4 pt-4">
          <Alert severity="warning" onClose={() => setAiKeyProblem(null)}>
            {aiKeyProblem === "no-key" ? t("aiKeyMissing") : t("aiKeyNotSelected")}{" "}
            <Link
              href={aiKeyProblem === "no-key" ? "/dashboard/llm/configure" : "/dashboard/settings"}
              className="underline"
            >
              {aiKeyProblem === "no-key" ? t("aiKeyMissingAction") : t("aiKeyNotSelectedAction")}
            </Link>
          </Alert>
        </div>
      )}

      {loadingHistory ? (
        <div className="flex-1 flex items-center justify-center text-muted-foreground text-sm">
          Loading conversation…
        </div>
      ) : (
        <ChatMessages messages={messages} onOptionCheck={handleOptionCheck} />
      )}

      <ChatInput
        message={inputMessage}
        setMessage={setInputMessage}
        attachments={inputAttachments}
        setAttachments={setInputAttachments}
        onSend={handleGuardedSend}
        conversationId={conversationId}
        isStreaming={isStreaming}
        isStopping={isStopping}
        onStop={stopGeneration}
      />
    </div>
  );
}
