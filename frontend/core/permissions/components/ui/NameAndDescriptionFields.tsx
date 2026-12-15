"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";
import { Input } from "@/core/components/ui/Input";
import { Textarea } from "@/core/components/ui/Textarea";

const NAME_MAX_LENGTH = 50;
const DESCRIPTION_MAX_LENGTH = 255;

/**
 * The name and description inputs of a role's or group's form, each as long as both allow.
 * `nameError` shows under the name, and the description is `descriptionRows` lines tall.
 */
export function NameAndDescriptionFields({
  name,
  description,
  nameError,
  descriptionRows,
  onNameChange,
  onDescriptionChange,
}: {
  name: string;
  description: string;
  nameError: string | undefined;
  descriptionRows: number;
  onNameChange: (name: string) => void;
  onDescriptionChange: (description: string) => void;
}) {
  const t = useTranslations("permissions.form");
  const id = useId();
  return (
    <>
      <Input
        id={`${id}-name`}
        label={t("name")}
        value={name}
        maxLength={NAME_MAX_LENGTH}
        error={nameError}
        onChange={(event) => onNameChange(event.target.value)}
        autoFocus
      />
      <Textarea
        id={`${id}-description`}
        label={t("description")}
        value={description}
        maxLength={DESCRIPTION_MAX_LENGTH}
        rows={descriptionRows}
        onChange={(event) => onDescriptionChange(event.target.value)}
      />
    </>
  );
}
