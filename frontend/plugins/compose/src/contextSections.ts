import type { ApiMessage, ChatMessage } from "@/plugins/compose/src/types";

type Section = NonNullable<ChatMessage["contextSections"]>[number];

function isSameSection(a: Section, b: Section): boolean {
  return a.name === b.name && a.source === b.source;
}

/**
 * The sections a finished reply drew on, as the author reads them under it. They come from the documents saved
 * in the reply's context, or from the sections saved with a reply that has none. Undefined when it has neither.
 */
export function getReplySections(
  message: Pick<ApiMessage, "context_documents" | "rag_sections">,
): ChatMessage["contextSections"] {
  if (message.context_documents?.length) {
    return message.context_documents.flatMap((document) =>
      document.sections.map((section) => {
        const headings = [section.chapter, section.section, section.subsection].filter(Boolean);
        return {
          type: section.subsection ? "subsection" : section.section ? "section" : "chapter",
          name: headings.join(" / ") || "General",
          source: document.name,
          state: "confirmed" as const,
        };
      }),
    );
  }
  return message.rag_sections?.map((section) => ({ ...section, state: "confirmed" as const }));
}

/**
 * The sections in the context of a reply being written, each with the state the author sees. A section the reply
 * already lists keeps its state. A section an earlier reply lists is confirmed at once, and any other starts as
 * scanning.
 */
export function getStreamedReplySections(
  sections: Section[],
  listedSections: Section[],
  earlierSections: Section[],
): Section[] {
  return sections.map((section) => {
    const listed = listedSections.find((s) => isSameSection(s, section));
    if (listed) return listed;
    const isInEarlierReply = earlierSections.some((s) => isSameSection(s, section));
    return isInEarlierReply ? section : { ...section, state: "scanning" };
  });
}
