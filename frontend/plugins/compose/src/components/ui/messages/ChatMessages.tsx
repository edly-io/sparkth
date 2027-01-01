import { useCallback, useEffect, useRef } from "react";
import { ChatMessage } from "@/plugins/compose/src/types";
import { UserMessage } from "@/plugins/compose/src/components/ui/messages/UserMessage";
import { AssistantMessage } from "@/plugins/compose/src/components/ui/messages/AssistantMessage";

interface ChatMessagesProps {
  messages: ChatMessage[];
  onOptionCheck: (option: string) => void;
  /** Sends a choice a proposed-call view answers as the author's message; resolves whether it was sent. */
  onAnswer: (answer: string) => Promise<boolean>;
}

export function ChatMessages({ messages, onOptionCheck, onAnswer }: ChatMessagesProps) {
  const bottomRef = useRef<HTMLDivElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const isNearBottomRef = useRef(true);

  const onScroll = useCallback(() => {
    const el = containerRef.current;
    if (!el) return;
    isNearBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  }, []);

  // New message added or stream completed — always scroll smooth.
  const lastContent = messages[messages.length - 1]?.content;
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, lastContent]);

  // Per-token streaming — scroll instantly only if already near bottom.
  const lastStreamedContent = messages[messages.length - 1]?.streamedContent;
  useEffect(() => {
    if (lastStreamedContent && isNearBottomRef.current) {
      bottomRef.current?.scrollIntoView({ behavior: "instant" });
    }
  }, [lastStreamedContent]);

  return (
    <div ref={containerRef} onScroll={onScroll} className="flex-1 overflow-y-auto p-6 space-y-6">
      {messages.map((msg, index) =>
        msg.role === "user" ? (
          <UserMessage key={msg.id} message={msg} />
        ) : (
          <AssistantMessage
            key={msg.id}
            message={msg}
            onOptionCheck={onOptionCheck}
            onAnswer={onAnswer}
            isLatest={index === messages.length - 1}
            reply={messages[index + 1]?.role === "user" ? messages[index + 1].content : undefined}
          />
        ),
      )}
      <div ref={bottomRef} />
    </div>
  );
}
