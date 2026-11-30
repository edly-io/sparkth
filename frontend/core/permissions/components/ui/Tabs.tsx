"use client";

import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import { twMerge } from "tailwind-merge";

/** The classes of one tab in a tab bar, marked when it is the open one. */
export function getTabClassName(active: boolean): string {
  return twMerge(
    "-mb-px block whitespace-nowrap border-b-2 px-4 py-3 text-sm transition-colors",
    active
      ? "border-primary-500 font-semibold text-primary-600 dark:text-primary-400"
      : "border-transparent font-medium text-muted-foreground hover:text-foreground",
  );
}

/**
 * A tab bar over the open tab's panel. Clicking a tab opens it, and so do the left and right arrow
 * keys, which wrap around at the ends.
 */
export function Tabs<Key extends string>({
  label,
  tabs,
  current,
  onChange,
  children,
}: {
  /** The tab bar's accessible name. */
  label: string;
  tabs: readonly { key: Key; label: string }[];
  current: Key;
  onChange: (key: Key) => void;
  /** The open tab's content. */
  children: ReactNode;
}) {
  const id = useId();
  const buttons = useRef(new Map<Key, HTMLButtonElement>());

  const openAdjacentTab = (event: KeyboardEvent, index: number) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (step === undefined) return;
    event.preventDefault();
    const { key } = tabs[(index + step + tabs.length) % tabs.length];
    onChange(key);
    buttons.current.get(key)?.focus();
  };

  return (
    <>
      <div
        role="tablist"
        aria-label={label}
        className="flex gap-1 overflow-x-auto border-b border-border"
      >
        {tabs.map(({ key, label: tabLabel }, index) => (
          <button
            key={key}
            ref={(button) => {
              if (button) buttons.current.set(key, button);
              else buttons.current.delete(key);
            }}
            type="button"
            role="tab"
            id={`${id}-tab-${key}`}
            aria-selected={key === current}
            aria-controls={`${id}-panel`}
            tabIndex={key === current ? 0 : -1}
            onClick={() => onChange(key)}
            onKeyDown={(event) => openAdjacentTab(event, index)}
            className={getTabClassName(key === current)}
          >
            {tabLabel}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-tab-${current}`}>
        {children}
      </div>
    </>
  );
}
