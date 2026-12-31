"use client";

import { useTranslations } from "next-intl";
import { createElement } from "react";
import type { ReactNode } from "react";

/** The tags whose element is kept as it is, with no attribute. */
const KEPT_TAGS = new Set([
  "p",
  "h2",
  "h3",
  "h4",
  "h5",
  "h6",
  "ul",
  "ol",
  "li",
  "strong",
  "em",
  "u",
  "s",
  "sup",
  "sub",
  "table",
  "tbody",
  "tr",
]);

const MAX_CELL_SPAN = 1000;

/** A cell span as a number, or undefined unless it is a whole number from 2 to the largest span. */
function getSpanOrUndefined(value: string | null): number | undefined {
  if (value === null || !/^\d+$/.test(value)) return undefined;
  const span = Number(value);
  return span >= 2 && span <= MAX_CELL_SPAN ? span : undefined;
}

const LINK_PROTOCOLS = new Set(["http:", "https:", "mailto:"]);
const YOUTUBE_HOST = "www.youtube.com";
const YOUTUBE_EMBED_PATH = "/embed/";

/** The address when it is a YouTube embed over https, the only video address the renderer writes; else null. */
function getYouTubeEmbedOrNull(address: string | null): string | null {
  if (!address) return null;
  try {
    const url = new URL(address);
    const isEmbed =
      url.protocol === "https:" &&
      url.hostname === YOUTUBE_HOST &&
      url.pathname.startsWith(YOUTUBE_EMBED_PATH);
    return isEmbed ? address : null;
  } catch {
    return null;
  }
}

/** The address as the URL parser reads it, or null when it has none of `protocols`. */
function getSafeAddressOrNull(address: string | null, protocols: Set<string>): string | null {
  if (!address) return null;
  try {
    return protocols.has(new URL(address).protocol) ? address : null;
  } catch {
    return null;
  }
}

interface NodeProps {
  node: Node;
}

function Children({ node }: NodeProps) {
  return Array.from(node.childNodes).map((child, index) => (
    <PreviewNode key={index} node={child} />
  ));
}

/** One node of the parsed html: kept as a React element, replaced by a chip or link, or shown as text. */
function PreviewNode({ node }: NodeProps): ReactNode {
  const t = useTranslations("storyboard.preview");
  if (node.nodeType === Node.TEXT_NODE) return node.textContent;
  if (!(node instanceof Element)) return null;
  const tag = node.tagName.toLowerCase();
  if (KEPT_TAGS.has(tag)) return createElement(tag, null, <Children node={node} />);
  switch (tag) {
    case "td":
      return (
        <td
          colSpan={getSpanOrUndefined(node.getAttribute("colspan"))}
          rowSpan={getSpanOrUndefined(node.getAttribute("rowspan"))}
        >
          <Children node={node} />
        </td>
      );
    case "br":
      return <br />;
    case "hr":
      return <hr />;
    case "a": {
      const href = getSafeAddressOrNull(node.getAttribute("href"), LINK_PROTOCOLS);
      if (!href) return <Children node={node} />;
      return (
        <a href={href} target="_blank" rel="noopener noreferrer" className="underline">
          <Children node={node} />
        </a>
      );
    }
    case "img": {
      const alt = node.getAttribute("alt")?.trim();
      return (
        <span className="rounded bg-neutral-100 px-1.5 py-0.5 text-xs dark:bg-neutral-800">
          {alt ? t("image", { alt }) : t("imageUnnamed")}
        </span>
      );
    }
    case "iframe": {
      const src = getYouTubeEmbedOrNull(node.getAttribute("src"));
      if (!src) return <Children node={node} />;
      const title = node.getAttribute("title")?.trim();
      return (
        <a href={src} target="_blank" rel="noopener noreferrer" className="underline">
          {title ? t("videoTitled", { title }) : t("video")}
        </a>
      );
    }
    default:
      return <Children node={node} />;
  }
}

/**
 * Course html shown as React elements, keeping only the tags the course renderer writes.
 *
 * An image becomes a chip with its description and a YouTube embed becomes a link to it. Any other tag
 * shows its text only. No attribute is kept except a web or mail address on a link and the spans of a cell.
 */
export function HtmlPreview({ html }: { html: string }) {
  const body = new DOMParser().parseFromString(html, "text/html").body;
  return (
    <div className="space-y-2 text-sm">
      <Children node={body} />
    </div>
  );
}
