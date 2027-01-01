/** An `https?://` address in a text, which ends on a character that is not sentence punctuation. */
const ADDRESS = /(https?:\/\/[^\s<>]*[^\s<>.,;:!?'")\]])/;

/** The path segments that name a way to open a file, not the file. */
const NON_NAME_SEGMENTS = ["view", "edit"];

/** The Google hosts whose paths hold a file's id and never its name. */
const NAMELESS_HOSTS = ["drive.google.com", "docs.google.com"];

/** One part of a text: words to show as they are, or an address to show as a link. */
export type TextPart = { text: string; url?: undefined } | { url: string; text?: undefined };

/**
 * A short name for an address, to show in its place.
 *
 * @param url The full `http` or `https` address.
 * @returns The last path segment that is not empty, `view` or `edit`, percent-decoded; the host for a Google
 * Drive or Docs address, or when the path has no such segment; the address itself when it cannot be read.
 */
export function getLinkLabel(url: string): string {
  if (!URL.canParse(url)) return url;
  const { hostname, pathname } = new URL(url);
  if (NAMELESS_HOSTS.includes(hostname)) return hostname;
  const name = pathname
    .split("/")
    .filter((segment) => segment !== "" && !NON_NAME_SEGMENTS.includes(segment))
    .pop();
  if (name === undefined) return hostname;
  try {
    return decodeURIComponent(name);
  } catch {
    // A `%` that starts no escape is part of the name.
    return name;
  }
}

/**
 * A text cut into its words and its `http` and `https` addresses, in reading order.
 *
 * @param text The text that may hold addresses.
 * @returns Parts that join back into `text`; an address never takes the punctuation that ends a sentence.
 */
export function splitLinks(text: string): TextPart[] {
  return text
    .split(ADDRESS)
    .map((part, index): TextPart => (index % 2 === 1 ? { url: part } : { text: part }))
    .filter((part) => part.url !== undefined || part.text !== "");
}
