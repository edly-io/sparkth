import { describe, it, expect } from "vitest";
import { renderHook } from "@testing-library/react";
import { useFormatter, useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { IntlTestProvider } from "@/lib/testing/intl";
import { linkErrorMessage } from "@/plugins/storyboard/src/linkErrors";
import type { StoryboardLinkError } from "@/plugins/storyboard/src/linkErrors";
import en from "@/plugins/storyboard/src/i18n/en.json";

function messageFor(error: Partial<StoryboardLinkError>): string {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <IntlTestProvider messages={en}>{children}</IntlTestProvider>
  );
  const { result } = renderHook(
    () => ({ t: useTranslations("storyboard.attach.errors"), format: useFormatter() }),
    { wrapper },
  );
  return linkErrorMessage(result.current.t, result.current.format, {
    link: "x",
    error: "not_recognised",
    readers: [],
    ...error,
  });
}

describe("linkErrorMessage", () => {
  it("lists the readable sources of a link no source recognises", () => {
    expect(messageFor({ readers: ["Google Docs", "Notion"] })).toBe(
      "Sparkth cannot read this link. It can read links from: Google Docs and Notion.",
    );
  });

  it("says only that the link cannot be read when no source can be read", () => {
    expect(messageFor({ readers: [] })).toBe("Sparkth cannot read this link.");
  });

  it("names the source that is not connected", () => {
    expect(messageFor({ error: "source_not_connected", source: "Google Docs" })).toBe(
      "Connect Google Docs to attach this link.",
    );
  });

  it("leaves the source out when it is not known and not connected", () => {
    expect(messageFor({ error: "source_not_connected", source: null })).toBe(
      "Connect the source of this link to attach it.",
    );
  });

  it("names the source that cannot read the link", () => {
    expect(messageFor({ error: "not_readable", source: "Google Docs" })).toBe(
      "Sparkth cannot read this link from Google Docs. Check that you have access to it.",
    );
  });

  it("leaves the source out when it is not known and not readable", () => {
    expect(messageFor({ error: "not_readable", source: null })).toBe(
      "Sparkth cannot read this link. Check that you have access to it.",
    );
  });

  it("tells the author to save the file as the source's format when it is not that format", () => {
    expect(messageFor({ error: "format_not_supported", source: "Google Docs" })).toBe(
      "This link is not a Google Docs file, so Sparkth cannot read it. Save a copy as Google Docs, then paste the new link.",
    );
  });

  it("leaves the source out when it is not known and the format is not supported", () => {
    expect(messageFor({ error: "format_not_supported", source: null })).toBe(
      "Sparkth cannot read this kind of file. Save a copy in a format it reads, then paste the new link.",
    );
  });
});
