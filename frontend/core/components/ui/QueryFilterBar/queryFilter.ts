/**
 * The query language behind a GitHub-style filter box: free words plus `key:value` qualifiers.
 *
 * A word whose key the caller knows is a filter; `key:a,b` and a repeated key both mean a OR b, and
 * different keys combine with AND. Every other word is free text that the item must contain.
 */

/** One value a qualifier accepts, with the text shown beside it in the suggestions. */
export interface QueryQualifierValue {
  value: string;
  description: string;
}

/** A `key:` the query understands, with the values it accepts. */
export interface QueryQualifier {
  key: string;
  description: string;
  values: QueryQualifierValue[];
}

/** A query split into lowercased free words and the values chosen for each known key. */
export interface ParsedQuery {
  words: string[];
  filters: Map<string, Set<string>>;
}

/** The whitespace-delimited word around the caret, as `[start, end)` offsets into the query. */
export interface ActiveWord {
  start: number;
  end: number;
  text: string;
}

/**
 * One suggestion for the active word: the `token` shown, the `replacement` for the word, and whether it
 * finishes the word (`complete`) or only starts a key.
 */
export interface QuerySuggestion {
  token: string;
  description: string;
  replacement: string;
  complete: boolean;
}

/**
 * Splits a query into lowercased free words and, per known key, the values chosen. Keys compare without case;
 * a known key with no value yet (`is:`) is dropped, so a half-typed qualifier filters nothing.
 */
export function parseQuery(text: string, keys: readonly string[]): ParsedQuery {
  const known = new Set(keys.map((key) => key.toLowerCase()));
  const words: string[] = [];
  const filters = new Map<string, Set<string>>();
  for (const word of text.toLowerCase().split(/\s+/).filter(Boolean)) {
    const colon = word.indexOf(":");
    const key = word.slice(0, colon);
    if (colon < 0 || !known.has(key)) {
      words.push(word);
      continue;
    }
    const values = word
      .slice(colon + 1)
      .split(",")
      .filter(Boolean);
    if (values.length === 0) continue;
    const chosen = filters.get(key) ?? new Set<string>();
    for (const value of values) chosen.add(value);
    filters.set(key, chosen);
  }
  return { words, filters };
}

/** Whether `text` contains every one of the lowercased `words`, ignoring case; true when there are none. */
export function matchesWords(text: string, words: readonly string[]): boolean {
  const haystack = text.toLowerCase();
  return words.every((word) => haystack.includes(word));
}

/** The whitespace-delimited word that contains the caret; empty, at the caret, when it touches no word. */
export function getActiveWord(text: string, caret: number): ActiveWord {
  const start = text.slice(0, caret).search(/\S*$/);
  const after = text.slice(caret).search(/\s/);
  const end = after < 0 ? text.length : caret + after;
  return { start, end, text: text.slice(start, end) };
}

/**
 * The keys that start with the active word or, once a known key and `:` are typed, that key's values that
 * start with the part after the last comma and are not already before it. Both keep the caller's order and
 * ignore case.
 */
export function getSuggestions(
  word: string,
  qualifiers: readonly QueryQualifier[],
): QuerySuggestion[] {
  const typed = word.toLowerCase();
  const colon = typed.indexOf(":");
  if (colon < 0) {
    return qualifiers
      .filter(({ key }) => key.toLowerCase().startsWith(typed))
      .map(({ key, description }) => ({
        token: `${key}:`,
        description,
        replacement: `${key}:`,
        complete: false,
      }));
  }
  const qualifier = qualifiers.find(({ key }) => key.toLowerCase() === typed.slice(0, colon));
  if (!qualifier) return [];
  const rest = word.slice(colon + 1);
  const prefix = rest.slice(0, rest.lastIndexOf(",") + 1);
  const partial = rest.slice(prefix.length).toLowerCase();
  const picked = new Set(prefix.toLowerCase().split(","));
  return qualifier.values
    .filter(({ value }) => {
      const candidate = value.toLowerCase();
      return candidate.startsWith(partial) && !picked.has(candidate);
    })
    .map(({ value, description }) => ({
      token: `${qualifier.key}:${value}`,
      description,
      replacement: `${qualifier.key}:${prefix}${value}`,
      complete: true,
    }));
}

/**
 * Replaces the active word with a suggestion. A complete suggestion is followed by one space, added unless the
 * next character already is one, and the caret lands after that space.
 */
export function applySuggestion(
  text: string,
  word: ActiveWord,
  suggestion: QuerySuggestion,
): { text: string; caret: number } {
  const tail = text.slice(word.end);
  const space = suggestion.complete && !/^\s/.test(tail) ? " " : "";
  const inserted = suggestion.replacement + space;
  const caret = word.start + suggestion.replacement.length + (suggestion.complete ? 1 : 0);
  return { text: text.slice(0, word.start) + inserted + tail, caret };
}
