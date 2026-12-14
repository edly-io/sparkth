import type { ApiMessage, ChatMessage } from "@/plugins/compose/src/types";

/**
 * The sections a finished reply drew on, as the author reads them under it. They come from the documents saved
 * in the reply's context, or from the sections saved with a reply that has none. Undefined when it has neither.
 */
export function getReplySections(
  message: Pick<ApiMessage, "context_documents" | "rag_sections">,
): ChatMessage["ragSections"] {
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
