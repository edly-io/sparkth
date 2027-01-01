import { describe, it, expect } from "vitest";

import { getLinkLabel, splitLinks } from "@/plugins/storyboard/src/links";

describe("getLinkLabel", () => {
  it("labels a link by its file name", () => {
    expect(getLinkLabel("https://cdn.example.com/files/week-1/Lesson%20Plan.pdf?v=2")).toBe(
      "Lesson Plan.pdf",
    );
  });

  it("skips a trailing slash and the view and edit segments", () => {
    expect(getLinkLabel("https://wiki.example.com/handbook/edit/")).toBe("handbook");
    expect(getLinkLabel("https://wiki.example.com/handbook/view")).toBe("handbook");
  });

  it("labels a drive link by its host", () => {
    expect(getLinkLabel("https://drive.google.com/file/d/1AbC/view?usp=sharing")).toBe(
      "drive.google.com",
    );
    expect(getLinkLabel("https://docs.google.com/document/d/1AbC/edit")).toBe("docs.google.com");
  });

  it("labels a link without a path by its host", () => {
    expect(getLinkLabel("https://example.com/")).toBe("example.com");
  });

  it("keeps a name whose percent-encoding is malformed", () => {
    expect(getLinkLabel("https://example.com/files/100%.pdf")).toBe("100%.pdf");
  });
});

describe("splitLinks", () => {
  it("splits a text into its words and its addresses", () => {
    expect(splitLinks("See https://example.com/a.pdf for details")).toEqual([
      { text: "See " },
      { url: "https://example.com/a.pdf" },
      { text: " for details" },
    ]);
  });

  it("leaves a sentence's punctuation out of the address", () => {
    expect(splitLinks("Read (https://example.com/a.pdf).")).toEqual([
      { text: "Read (" },
      { url: "https://example.com/a.pdf" },
      { text: ")." },
    ]);
  });

  it("gives a text without an address as one part", () => {
    expect(splitLinks("No link here")).toEqual([{ text: "No link here" }]);
  });
});
