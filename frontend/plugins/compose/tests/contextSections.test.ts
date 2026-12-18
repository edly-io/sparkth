import { describe, it, expect } from "vitest";

import { getReplySections, getStreamedReplySections } from "@/plugins/compose/src/contextSections";

const BIOLOGY = {
  document_id: 10,
  name: "Biology.pdf",
  sections: [
    { chapter: "Cells", section: null, subsection: null },
    { chapter: "Cells", section: "Nucleus", subsection: null },
    { chapter: "Cells", section: "Nucleus", subsection: "DNA" },
  ],
};

describe("getReplySections", () => {
  it("lists each section in the reply's context under its document, named by its headings", () => {
    expect(getReplySections({ context_documents: [BIOLOGY] })).toEqual([
      { type: "chapter", name: "Cells", source: "Biology.pdf", state: "confirmed" },
      { type: "section", name: "Cells / Nucleus", source: "Biology.pdf", state: "confirmed" },
      {
        type: "subsection",
        name: "Cells / Nucleus / DNA",
        source: "Biology.pdf",
        state: "confirmed",
      },
    ]);
  });

  it("names a section with no headings General", () => {
    const untitled = { ...BIOLOGY, sections: [{ chapter: null, section: null, subsection: null }] };

    expect(getReplySections({ context_documents: [untitled] })).toEqual([
      { type: "chapter", name: "General", source: "Biology.pdf", state: "confirmed" },
    ]);
  });

  it("lists the sections in the reply's context when the reply also has sections saved with it", () => {
    const cells = { ...BIOLOGY, sections: [{ chapter: "Cells", section: null, subsection: null }] };
    const ragSections = [{ type: "chapter", name: "Light", source: "Physics.pdf" }];

    expect(getReplySections({ context_documents: [cells], rag_sections: ragSections })).toEqual([
      { type: "chapter", name: "Cells", source: "Biology.pdf", state: "confirmed" },
    ]);
  });

  it("uses the sections saved with an older reply when it has no documents in its context", () => {
    const ragSections = [{ type: "chapter", name: "Light", source: "Physics.pdf" }];

    expect(getReplySections({ context_documents: null, rag_sections: ragSections })).toEqual([
      { type: "chapter", name: "Light", source: "Physics.pdf", state: "confirmed" },
    ]);
  });

  it("returns nothing for a reply that drew on no section", () => {
    expect(getReplySections({})).toBeUndefined();
  });
});

describe("getStreamedReplySections", () => {
  const CELLS = {
    type: "chapter",
    name: "Cells",
    source: "Biology.pdf",
    state: "confirmed" as const,
  };
  const LIGHT = {
    type: "chapter",
    name: "Light",
    source: "Physics.pdf",
    state: "confirmed" as const,
  };

  it("starts a section no reply lists as scanning", () => {
    expect(getStreamedReplySections([CELLS], [], [])).toEqual([{ ...CELLS, state: "scanning" }]);
  });

  it("confirms at once a section an earlier reply lists", () => {
    expect(getStreamedReplySections([CELLS, LIGHT], [], [CELLS])).toEqual([
      CELLS,
      { ...LIGHT, state: "scanning" },
    ]);
  });

  it("keeps the state of a section the reply already lists", () => {
    const scanning = { ...CELLS, state: "scanning" as const };

    expect(getStreamedReplySections([CELLS, LIGHT], [scanning, LIGHT], [])).toEqual([
      scanning,
      LIGHT,
    ]);
  });

  it("tells apart sections of the same name in different documents", () => {
    const otherCells = { ...CELLS, source: "Anatomy.pdf" };

    expect(getStreamedReplySections([otherCells], [], [CELLS])).toEqual([
      { ...otherCells, state: "scanning" },
    ]);
  });
});
