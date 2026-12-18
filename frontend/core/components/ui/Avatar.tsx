import type { LucideIcon } from "lucide-react";
import { twMerge } from "tailwind-merge";

const shapeClasses = {
  circle: "rounded-full",
  square: "rounded-lg",
} as const;

const sizeClasses = {
  md: { avatar: "h-9 w-9 text-sm", icon: "h-4 w-4" },
  lg: { avatar: "h-12 w-12 text-base", icon: "h-6 w-6" },
} as const;

/** How big an avatar is drawn. */
export type AvatarSize = keyof typeof sizeClasses;

type AvatarProps = ({ name: string; icon?: never } | { icon: LucideIcon; name?: never }) & {
  shape?: keyof typeof shapeClasses;
  size?: AvatarSize;
  className?: string;
};

/**
 * A decorative avatar: the first initial of `name`, or `icon`, in a circle or a rounded square,
 * medium-sized unless `size` says otherwise.
 */
export function Avatar({
  name,
  icon: Icon,
  shape = "circle",
  size = "md",
  className,
}: AvatarProps) {
  return (
    <span
      aria-hidden="true"
      className={twMerge(
        "flex shrink-0 items-center justify-center bg-surface-variant font-semibold text-muted-foreground",
        sizeClasses[size].avatar,
        shapeClasses[shape],
        className,
      )}
    >
      {Icon ? (
        <Icon className={sizeClasses[size].icon} />
      ) : (
        (Array.from(name.trim())[0] ?? "").toUpperCase()
      )}
    </span>
  );
}
