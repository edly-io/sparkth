"use client";

import { Children, useId, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";

/** Links a category shows before it scrolls; `max-h-[216px]` below fits five 40px links and their gaps. */
const MAX_VISIBLE_LINKS = 5;

interface SidebarCategoryProps {
  label: string;
  isCollapsed?: boolean;
  children: ReactNode;
}

/**
 * A titled group of sidebar links that opens and closes from its heading.
 * It hides when it has no links and scrolls when it has more than five.
 */
export function SidebarCategory({ label, isCollapsed = false, children }: SidebarCategoryProps) {
  const [isOpen, setIsOpen] = useState(true);
  const linksId = useId();
  const linkCount = Children.toArray(children).length;

  if (linkCount === 0) return null;

  const Chevron = isOpen ? ChevronDown : ChevronRight;

  return (
    <div className={isCollapsed ? "border-t border-border pt-2 first:border-t-0 first:pt-0" : ""}>
      {!isCollapsed && (
        <button
          type="button"
          aria-expanded={isOpen}
          aria-controls={linksId}
          onClick={() => setIsOpen(!isOpen)}
          className="w-full flex items-center justify-between px-3 min-h-[40px] rounded-lg text-xs font-semibold uppercase tracking-wider text-muted-foreground hover:bg-surface-variant"
        >
          {label}
          <Chevron className="w-4 h-4" aria-hidden="true" />
        </button>
      )}
      {(isOpen || isCollapsed) && (
        <div
          id={linksId}
          role="group"
          aria-label={label}
          className={`space-y-1 ${linkCount > MAX_VISIBLE_LINKS ? "max-h-[216px] overflow-y-auto" : ""}`}
        >
          {children}
        </div>
      )}
    </div>
  );
}
