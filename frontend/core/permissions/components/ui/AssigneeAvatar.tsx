import { Users } from "lucide-react";

/**
 * A decorative avatar beside an assignee's name: a person's first initial in a circle, or an icon
 * in a square for a group.
 */
export function AssigneeAvatar({ name, isGroup }: { name: string; isGroup: boolean }) {
  if (isGroup) {
    return (
      <span
        aria-hidden="true"
        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-secondary-50 text-secondary-700 dark:bg-secondary-900/30 dark:text-secondary-300"
      >
        <Users className="h-4 w-4" />
      </span>
    );
  }
  return (
    <span
      aria-hidden="true"
      className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-surface-variant text-sm font-semibold text-muted-foreground"
    >
      {(Array.from(name.trim())[0] ?? "").toUpperCase()}
    </span>
  );
}
