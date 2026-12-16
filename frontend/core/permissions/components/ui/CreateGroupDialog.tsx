"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Button } from "@/core/components/ui/Button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/core/components/ui/Dialog";
import { NameAndDescriptionFields } from "@/core/permissions/components/ui/NameAndDescriptionFields";
import { useFormSubmit } from "@/core/permissions/hooks";
import type { GroupCreate } from "@/core/permissions/types";

/**
 * Asks for a new group's name and description and calls `onCreate` with them, trimmed, an empty
 * description as none. Render it only while it should be open. It stays busy once the group is
 * created, for the caller to take away; it stays open with a message when the name is taken or
 * creating fails, and can't be closed while creating.
 */
export function CreateGroupDialog({
  onCreate,
  onClose,
}: {
  onCreate: (group: GroupCreate) => Promise<void>;
  onClose: () => void;
}) {
  const t = useTranslations("permissions.groups");
  const tForm = useTranslations("permissions.form");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const { submitting, nameError, failed, handleSubmit } = useFormSubmit(t("form.nameTaken"));

  return (
    <Dialog open onOpenChange={(isOpen) => !isOpen && !submitting && onClose()}>
      <DialogContent className="sm:max-w-md md:max-w-md lg:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("create.title")}</DialogTitle>
          <DialogDescription>{t("create.intro")}</DialogDescription>
        </DialogHeader>
        <form
          onSubmit={handleSubmit(() =>
            onCreate({ name: name.trim(), description: description.trim() || null }),
          )}
          className="space-y-4"
        >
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
              {t("create.failed")}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose} disabled={submitting}>
              {tForm("cancel")}
            </Button>
            <Button type="submit" loading={submitting} disabled={!name.trim()}>
              {t("create.submit")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
