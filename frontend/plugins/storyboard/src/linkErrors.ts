import type { useFormatter, useTranslations } from "next-intl";

import type { Schema } from "@/lib/api";

/** Why one pasted link was not attached, with the source label the backend sent for it. */
export type StoryboardLinkError = Schema<"StoryboardLinkError">;

/**
 * The message that tells the author why a pasted link was not attached.
 *
 * - A link no source recognises names the readable sources, or says only that it cannot be read when there are none.
 * - A link from a source that is not connected or cannot read it names the source, or leaves it out when unknown.
 * - A link to a file the source holds but cannot read as a storyboard asks for a copy in the source's own format.
 *
 * @param t The translator of the `storyboard.attach.errors` messages.
 * @param format The formatter that joins the source labels the way the locale does.
 * @param error The error the server reported for the link.
 * @returns The message for the link's error.
 */
export function linkErrorMessage(
  t: ReturnType<typeof useTranslations<"storyboard.attach.errors">>,
  format: ReturnType<typeof useFormatter>,
  error: StoryboardLinkError,
): string {
  const source = error.source;
  switch (error.error) {
    case "source_not_connected":
      return source ? t("sourceNotConnected", { source }) : t("sourceNotConnectedNoSource");
    case "not_readable":
      return source ? t("notReadable", { source }) : t("notReadableNoSource");
    case "format_not_supported":
      return source ? t("formatNotSupported", { source }) : t("formatNotSupportedNoSource");
    case "not_recognised":
      return error.readers.length > 0
        ? t("notRecognised", { readers: format.list(error.readers, { type: "conjunction" }) })
        : t("notRecognisedNoReaders");
  }
}
