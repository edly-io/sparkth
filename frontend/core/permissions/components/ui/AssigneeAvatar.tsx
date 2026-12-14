import { Avatar, type AvatarSize } from "@/core/components/ui/Avatar";
import { GroupAvatar } from "@/core/permissions/components/ui/GroupAvatar";

/** The avatar beside an assignee's name: a person's first initial, or the group icon for a group. */
export function AssigneeAvatar({
  name,
  isGroup,
  size,
}: {
  name: string;
  isGroup: boolean;
  size?: AvatarSize;
}) {
  if (isGroup) return <GroupAvatar size={size} />;
  return <Avatar name={name} size={size} />;
}
