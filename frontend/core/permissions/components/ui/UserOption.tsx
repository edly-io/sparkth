import type { ReactNode } from "react";
import { Avatar } from "@/core/components/ui/Avatar";
import { OptionText } from "@/core/permissions/components/ui/OptionText";
import type { UserSummary } from "@/core/users/client";

/** A user as a search lists them, with `children` at the end. */
export function UserOption({ user, children }: { user: UserSummary; children?: ReactNode }) {
  return (
    <span className="flex items-center gap-3">
      <Avatar name={user.name} />
      <OptionText name={user.name} detail={`${user.email} · ${user.username}`} />
      {children}
    </span>
  );
}
