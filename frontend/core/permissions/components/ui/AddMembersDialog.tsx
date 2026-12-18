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
import { MAX_ASSIGNEES } from "@/core/permissions/constants";
import type { SelectedUser } from "@/core/permissions/types";
import { MIN_SEARCH_QUERY_LENGTH } from "@/core/users/constants";

/** Lets Escape close the search's matches without closing the dialog. */
function keepDialogOpen(event: KeyboardEvent) {
  if (
    event.target instanceof HTMLElement &&
    event.target.getAttribute("aria-expanded") === "true"
  ) {
    event.preventDefault();
  }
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
  const [failed, setFailed] = useState(false);

  const add = async () => {
    setAdding(true);
    setFailed(false);
    try {
      await onAdd(users.map(({ id }) => id));
    } catch (error) {
      console.error(`Adding members to ${groupName} failed:`, error);
      setFailed(true);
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
            hint={tUsers("hint", { min: MIN_SEARCH_QUERY_LENGTH, max: MAX_ASSIGNEES })}
            getNoMatches={(search) => t("noMatches", { search })}
            multiple
            selected={users}
            onChange={setUsers}
          />
          {failed && (
            <p role="alert" className="text-sm text-error-600">
              {t("failed")}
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
