import { Users } from "lucide-react";
import { Avatar, type AvatarSize } from "@/core/components/ui/Avatar";

/** The tinted icon that stands for a group, medium-sized unless `size` says otherwise. */
export function GroupAvatar({ size }: { size?: AvatarSize }) {
  return (
    <Avatar
      icon={Users}
      shape="square"
      size={size}
      className="bg-primary-50 text-primary-700 dark:bg-primary-900/30 dark:text-primary-300"
    />
  );
}
