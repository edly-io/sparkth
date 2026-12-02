import type { LucideIcon } from "lucide-react";
import { twMerge } from "tailwind-merge";

const shapeClasses = {
  circle: "rounded-full",
  square: "rounded-lg",
} as const;

type AvatarProps = ({ name: string; icon?: never } | { icon: LucideIcon; name?: never }) & {
  shape?: keyof typeof shapeClasses;
  className?: string;
};

/** A decorative avatar: the first initial of `name`, or `icon`, in a circle or a rounded square. */
export function Avatar({ name, icon: Icon, shape = "circle", className }: AvatarProps) {
  return (
    <span
      aria-hidden="true"
      className={twMerge(
        "flex h-9 w-9 shrink-0 items-center justify-center bg-surface-variant text-sm font-semibold text-muted-foreground",
        shapeClasses[shape],
        className,
      )}
    >
      {Icon ? <Icon className="h-4 w-4" /> : (Array.from(name.trim())[0] ?? "").toUpperCase()}
    </span>
  );
}
