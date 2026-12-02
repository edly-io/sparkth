import { Users } from "lucide-react";
import { Avatar } from "@/core/components/ui/Avatar";

/** The avatar beside an assignee's name: a person's first initial, or a tinted icon for a group. */
export function AssigneeAvatar({ name, isGroup }: { name: string; isGroup: boolean }) {
  if (!isGroup) return <Avatar name={name} />;
  return (
    <Avatar
      icon={Users}
      shape="square"
      className="bg-secondary-50 text-secondary-700 dark:bg-secondary-900/30 dark:text-secondary-300"
    />
  );
}
