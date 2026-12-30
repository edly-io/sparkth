"use client";

import { useId, useState } from "react";
import { useFormatter, useTranslations } from "next-intl";

import type { AttachedDocument, AttachmentPickerProps } from "@/plugins/compose/lib";
import { useAuth } from "@/lib/auth/hooks";
import { Button } from "@/lib/components/ui/Button";
import { Textarea } from "@/lib/components/ui/Textarea";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/lib/components/ui/Dialog";
import { attachStoryboards } from "@/plugins/storyboard/src/client";
import { linkErrorMessage } from "@/plugins/storyboard/src/linkErrors";
import type { StoryboardLinkError } from "@/plugins/storyboard/src/linkErrors";

/** The non-empty lines of the pasted text, each trimmed. */
function getLinks(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line !== "");
}

/**
 * The dialog where the author pastes storyboard links, one per line, and attaches them.
 *
 * - Documents attached so far are kept and handed over once, when the dialog finishes.
 * - A link that was not attached stays in the field and is listed with the reason.
 * - Closing after some links were attached hands over their documents instead of dropping them.
 */
export default function AttachmentPicker({ selected, onSelect, onClose }: AttachmentPickerProps) {
  const t = useTranslations("storyboard.picker");
  const errorsT = useTranslations("storyboard.attach.errors");
  const format = useFormatter();
  const { token } = useAuth();
  const fieldId = useId();
  const errorsId = useId();
  const [text, setText] = useState("");
  const [errors, setErrors] = useState<StoryboardLinkError[]>([]);
  const [failed, setFailed] = useState(false);
  const [attaching, setAttaching] = useState(false);
  const [added, setAdded] = useState<AttachedDocument[]>([]);

  const links = getLinks(text);

  // Hands over what was attached, or only closes when nothing was.
  const finish = (attached: AttachedDocument[]) => {
    if (attached.length > 0) onSelect([...selected, ...attached]);
    else onClose();
  };

  const handleAttach = async () => {
    if (!token || links.length === 0) return;
    setAttaching(true);
    setErrors([]);
    setFailed(false);
    try {
      const response = await attachStoryboards(token, links);
      const known = new Set([...selected, ...added].map((document) => document.documentId));
      const attached = [
        ...added,
        ...response.documents
          .filter((document) => !known.has(document.id))
          .map((document) => ({ documentId: document.id, name: document.name })),
      ];
      if (response.errors.length === 0) {
        finish(attached);
        return;
      }
      setAdded(attached);
      setErrors(response.errors);
      setText(response.errors.map((error) => error.link).join("\n"));
    } catch {
      setFailed(true);
    }
    setAttaching(false);
  };

  return (
    <Dialog open onOpenChange={(open) => !open && finish(added)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("description")}</DialogDescription>
        </DialogHeader>

        <Textarea
          id={fieldId}
          label={t("links")}
          value={text}
          onChange={(event) => setText(event.target.value)}
          rows={5}
          aria-describedby={errors.length > 0 ? errorsId : undefined}
          aria-invalid={errors.length > 0 || undefined}
        />

        {failed && (
          <p role="alert" className="text-sm text-error-600 dark:text-error-400">
            {t("failed")}
          </p>
        )}
        {added.length > 0 && (
          <p className="text-sm text-foreground">
            {t("attached", { names: format.list(added.map((document) => document.name)) })}
          </p>
        )}
        {errors.length > 0 && (
          <ul
            id={errorsId}
            role="alert"
            className="space-y-2 text-sm text-error-600 dark:text-error-400"
          >
            {errors.map((error) => (
              <li key={error.link}>
                <span className="block break-all font-medium">{error.link}</span>
                <span>{linkErrorMessage(errorsT, format, error)}</span>
              </li>
            ))}
          </ul>
        )}

        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => finish(added)}>
            {t("cancel")}
          </Button>
          <Button onClick={handleAttach} disabled={attaching || links.length === 0}>
            {attaching ? t("attaching") : t("attach")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
