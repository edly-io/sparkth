import type { ReactNode } from "react";
import { Avatar } from "@/core/components/ui/Avatar";
import type { UserSummary } from "@/core/users/client";

/** A user in a search's list: their avatar, name, email and username, then `children`. */
export function UserOption({ user, children }: { user: UserSummary; children?: ReactNode }) {
  return (
    <span className="flex items-center gap-3">
      <Avatar name={user.name} />
      <span className="min-w-0 flex-1 break-words">
        <span className="block text-sm font-medium text-foreground">{user.name}</span>
        <span className="block text-[13px] text-muted-foreground">
          {user.email} · {user.username}
        </span>
      </span>
      {children}
    </span>
  );
}
