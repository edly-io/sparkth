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
import type { RoleResponse, RoleUpdate } from "@/core/permissions/types";

type RoleDetails = Pick<RoleResponse, "name" | "description">;

/**
 * Edits a role's name and description, starting from `role`'s. Save is enabled once either changes
 * and the name isn't blank, and calls `onSave` with only what changed, trimmed. Closes once saved;
 * stays open with a message when the name is taken or saving fails.
 */
export function EditRoleDialog({
  open,
  role,
  onSave,
  onClose,
}: {
  open: boolean;
  role: RoleDetails;
  onSave: (details: RoleUpdate) => Promise<void>;
  onClose: () => void;
}) {
  const t = useTranslations("permissions.roles.edit");
  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent aria-describedby={undefined} className="sm:max-w-md md:max-w-md lg:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
        </DialogHeader>
        {/* Mounted per opening, so the form starts from the role's details each time. */}
        <DetailsForm role={role} onSave={onSave} onClose={onClose} />
      </DialogContent>
    </Dialog>
  );
}

function DetailsForm({
  role,
  onSave,
  onClose,
}: {
  role: RoleDetails;
  onSave: (details: RoleUpdate) => Promise<void>;
  onClose: () => void;
}) {
  const t = useTranslations("permissions.roles");
  const tForm = useTranslations("permissions.form");
  const [name, setName] = useState(role.name);
  const [description, setDescription] = useState(role.description ?? "");
  const { submitting, nameError, failed, handleSubmit } = useFormSubmit(t("form.nameTaken"));
  const changes: RoleUpdate = {
    ...(name.trim() !== role.name.trim() && { name: name.trim() }),
    ...(description.trim() !== (role.description ?? "").trim() && {
      description: description.trim(),
    }),
  };
  const changed = Object.keys(changes).length > 0;

  return (
    <form
      onSubmit={handleSubmit(async () => {
        await onSave(changes);
        onClose();
      })}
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
          {t("edit.failed")}
        </p>
      )}
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onClose} disabled={submitting}>
          {tForm("cancel")}
        </Button>
        <Button type="submit" loading={submitting} disabled={!name.trim() || !changed}>
          {t("edit.save")}
        </Button>
      </DialogFooter>
    </form>
  );
}
