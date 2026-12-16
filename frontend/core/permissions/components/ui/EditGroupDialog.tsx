"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Button } from "@/core/components/ui/Button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/core/components/ui/Dialog";
import { NameAndDescriptionFields } from "@/core/permissions/components/ui/NameAndDescriptionFields";
import { useFormSubmit } from "@/core/permissions/hooks";
import type { GroupResponse, GroupUpdate } from "@/core/permissions/types";

/**
 * Edits a group's name and description and calls `onSave` with only what changed, trimmed.
 * Render it only while open: it stays open and busy once saved, for the caller to take away.
 */
export function EditGroupDialog({
  group,
  onSave,
  onClose,
}: {
  group: Pick<GroupResponse, "name" | "description">;
  onSave: (changes: GroupUpdate) => Promise<void>;
  onClose: () => void;
}) {
  const t = useTranslations("permissions.groups");
  const tForm = useTranslations("permissions.form");
  const [name, setName] = useState(group.name);
  const [description, setDescription] = useState(group.description ?? "");
  const { submitting, nameError, failed, handleSubmit } = useFormSubmit(t("form.nameTaken"));

  const changes: GroupUpdate = {
    ...(name.trim() !== group.name.trim() && { name: name.trim() }),
    ...(description.trim() !== (group.description ?? "").trim() && {
      description: description.trim(),
    }),
  };
  const changed = Object.keys(changes).length > 0;

  return (
    <Dialog open onOpenChange={(isOpen) => !isOpen && !submitting && onClose()}>
      <DialogContent aria-describedby={undefined} className="sm:max-w-md md:max-w-md lg:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("edit.title")}</DialogTitle>
        </DialogHeader>
        <form onSubmit={handleSubmit(() => onSave(changes))} className="space-y-4">
          <NameAndDescriptionFields
            name={name}
            description={description}
            nameError={nameError}
            descriptionRows={2}
            onNameChange={setName}
            onDescriptionChange={setDescription}
          />
          {failed && (
            <p role="alert" className="text-sm text-error-600">
              {t("edit.failed")}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose} disabled={submitting}>
              {tForm("cancel")}
            </Button>
            <Button type="submit" loading={submitting} disabled={!changed || !name.trim()}>
              {t("edit.save")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
