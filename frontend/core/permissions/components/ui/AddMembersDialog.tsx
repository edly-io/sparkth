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
import { UserPicker } from "@/core/permissions/components/ui/UserPicker";
import { MAX_MEMBERS_ADDED } from "@/core/permissions/constants";
import type { SelectedUser } from "@/core/permissions/types";
import { MIN_SEARCH_QUERY_LENGTH } from "@/core/users/constants";
import { isForbiddenError, isNotFoundError } from "@/lib/api/errors";

/** Lets Escape close the search's matches without closing the dialog. */
function keepDialogOpen(event: KeyboardEvent) {
  if (
    event.target instanceof HTMLElement &&
    event.target.getAttribute("aria-expanded") === "true"
  ) {
    event.preventDefault();
  }
}

/** The message for a failed add: why, when trying again can't help, else to try again. */
function getAddFailedKey(error: unknown): "forbidden" | "notFound" | "failed" {
  if (isForbiddenError(error)) return "forbidden";
  return isNotFoundError(error) ? "notFound" : "failed";
}

/**
 * Asks which users to add to the group. Can't be closed while adding, and stays open with a message
 * if adding fails.
 */
export function AddMembersDialog({
  groupName,
  onAdd,
  onClose,
}: {
  groupName: string;
  onAdd: (userIds: number[]) => Promise<void>;
  onClose: () => void;
}) {
  const t = useTranslations("permissions.groups.members.add");
  const tUsers = useTranslations("permissions.assign.users");
  const tForm = useTranslations("permissions.form");
  const [users, setUsers] = useState<SelectedUser[]>([]);
  const [adding, setAdding] = useState(false);
  const [failure, setFailure] = useState<ReturnType<typeof getAddFailedKey> | null>(null);

  const add = async () => {
    setAdding(true);
    setFailure(null);
    try {
      await onAdd(users.map(({ id }) => id));
    } catch (error) {
      console.error(`Adding members to ${groupName} failed:`, error);
      setFailure(getAddFailedKey(error));
      // After adding, the caller closes the dialog, so only a failure ends the busy state.
      setAdding(false);
    }
  };

  return (
    <Dialog open onOpenChange={(isOpen) => !isOpen && !adding && onClose()}>
      {/* Visible overflow, so the list of matching users can hang below the dialog's edge. */}
      <DialogContent
        className="overflow-visible sm:max-w-lg md:max-w-lg lg:max-w-lg"
        onEscapeKeyDown={keepDialogOpen}
      >
        <DialogHeader>
          <DialogTitle>{t("title", { group: groupName })}</DialogTitle>
          <DialogDescription>{t("intro")}</DialogDescription>
        </DialogHeader>
        {/* No form: Enter in the search box would add before the user has finished picking. */}
        <div className="space-y-4">
          <UserPicker
            label={tUsers("label")}
            hint={tUsers("hint", { min: MIN_SEARCH_QUERY_LENGTH, max: MAX_MEMBERS_ADDED })}
            getNoMatches={(search) => t("noMatches", { search })}
            max={MAX_MEMBERS_ADDED}
            selected={users}
            onChange={setUsers}
          />
          {failure && (
            <p role="alert" className="text-sm text-error-600">
              {t(failure)}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose} disabled={adding}>
              {tForm("cancel")}
            </Button>
            <Button
              loading={adding}
              spinnerLabel={t("pending")}
              disabled={users.length === 0}
              onClick={add}
            >
              {t("submit")}
            </Button>
          </DialogFooter>
        </div>
      </DialogContent>
    </Dialog>
  );
}
