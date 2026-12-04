import { describe, it, expect } from "vitest";

import {
  applySuggestion,
  getActiveWord,
  getSuggestions,
  matchesWords,
  parseQuery,
  type QueryQualifier,
} from "@/core/components/ui/QueryFilterBar/queryFilter";

const QUALIFIERS: QueryQualifier[] = [
  {
    key: "is",
    description: "Status",
    values: [
      { value: "enabled", description: "On" },
      { value: "disabled", description: "Off" },
      { value: "blocked", description: "Admin off" },
    ],
  },
  { key: "has", description: "Feature", values: [{ value: "config", description: "Has config" }] },
];

const CAPITAL_QUALIFIERS: QueryQualifier[] = [
  { key: "Is", description: "Status", values: [{ value: "Enabled", description: "On" }] },
];

describe("parseQuery", () => {
  it("lowercases free words and drops extra spaces", () => {
    expect(parseQuery("  Canvas   moodle ", ["is"])).toEqual({
      words: ["canvas", "moodle"],
      filters: new Map(),
    });
  });

  it("reads a known qualifier as a filter", () => {
    const parsed = parseQuery("is:enabled canvas", ["is"]);
    expect(parsed.filters.get("is")).toEqual(new Set(["enabled"]));
    expect(parsed.words).toEqual(["canvas"]);
  });

  it("reads comma values as alternatives", () => {
    expect(parseQuery("is:enabled,,disabled", ["is"]).filters.get("is")).toEqual(
      new Set(["enabled", "disabled"]),
    );
  });

  it("merges a repeated key", () => {
    expect(parseQuery("is:enabled is:blocked", ["is"]).filters.get("is")).toEqual(
      new Set(["enabled", "blocked"]),
    );
  });

  it("ignores case in keys and values", () => {
    expect(parseQuery("IS:Enabled", ["is"]).filters.get("is")).toEqual(new Set(["enabled"]));
  });

  it("ignores a key with no value yet", () => {
    expect(parseQuery("is: is:,", ["is"])).toEqual({ words: [], filters: new Map() });
  });

  it("keeps an unknown qualifier as a free word", () => {
    expect(parseQuery("foo:bar", ["is"]).words).toEqual(["foo:bar"]);
  });
});

describe("matchesWords", () => {
  it("needs every word", () => {
    expect(matchesWords("Create Course", ["course", "cre"])).toBe(true);
    expect(matchesWords("Create Course", ["course", "canvas"])).toBe(false);
  });

  it("matches anything with no words", () => {
    expect(matchesWords("Canvas", [])).toBe(true);
  });
});

describe("getActiveWord", () => {
  it("finds the word around the caret", () => {
    expect(getActiveWord("is:d canvas", 4)).toEqual({ start: 0, end: 4, text: "is:d" });
  });

  it("is empty after a trailing space", () => {
    expect(getActiveWord("canvas ", 7)).toEqual({ start: 7, end: 7, text: "" });
  });

  it("is empty between two spaces", () => {
    expect(getActiveWord("a  b", 2)).toEqual({ start: 2, end: 2, text: "" });
  });
});

describe("getSuggestions", () => {
  it("offers every key for an empty word", () => {
    expect(getSuggestions("", QUALIFIERS).map((s) => s.token)).toEqual(["is:", "has:"]);
  });

  it("offers keys by prefix, ignoring case", () => {
    expect(getSuggestions("I", QUALIFIERS)).toEqual([
      { token: "is:", description: "Status", replacement: "is:", complete: false },
    ]);
  });

  it("offers a key's values once the key is typed", () => {
    expect(getSuggestions("is:", QUALIFIERS).map((s) => s.token)).toEqual([
      "is:enabled",
      "is:disabled",
      "is:blocked",
    ]);
  });

  it("completes the last part of a comma list", () => {
    expect(getSuggestions("is:enabled,d", QUALIFIERS)).toEqual([
      {
        token: "is:disabled",
        description: "Off",
        replacement: "is:enabled,disabled",
        complete: true,
      },
    ]);
  });

  it("leaves out the values already in the comma list", () => {
    expect(getSuggestions("is:Enabled,", QUALIFIERS).map((s) => s.token)).toEqual([
      "is:disabled",
      "is:blocked",
    ]);
  });

  it("offers a key the caller wrote in capitals", () => {
    expect(getSuggestions("i", CAPITAL_QUALIFIERS).map((s) => s.token)).toEqual(["Is:"]);
  });

  it("offers the values of a key the caller wrote in capitals", () => {
    expect(getSuggestions("is:en", CAPITAL_QUALIFIERS).map((s) => s.token)).toEqual(["Is:Enabled"]);
  });

  it("offers nothing for an unknown key", () => {
    expect(getSuggestions("foo:", QUALIFIERS)).toEqual([]);
  });
});

describe("applySuggestion", () => {
  it("rewrites only the word at the caret, without a double space", () => {
    const [disabled] = getSuggestions("is:d", QUALIFIERS);
    expect(applySuggestion("is:d canvas", { start: 0, end: 4, text: "is:d" }, disabled)).toEqual({
      text: "is:disabled canvas",
      caret: 12,
    });
  });

  it("adds a space after a value at the end", () => {
    const [enabled] = getSuggestions("is:e", QUALIFIERS);
    expect(applySuggestion("canvas is:e", { start: 7, end: 11, text: "is:e" }, enabled)).toEqual({
      text: "canvas is:enabled ",
      caret: 18,
    });
  });

  it("adds no space after a key", () => {
    const [isKey] = getSuggestions("i", QUALIFIERS);
    expect(applySuggestion("ca", { start: 0, end: 2, text: "ca" }, isKey)).toEqual({
      text: "is:",
      caret: 3,
    });
  });
});
