"use client";

import { useId, useState, type ReactNode } from "react";
import { Switch } from "@/core/components/ui/Switch";

// The row's on/off status, coloured by whether it's on.
function StatusBadge({ active, label }: { active: boolean; label: string }) {
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${
        active
          ? "bg-success-50 text-success-700 dark:bg-success-900/30 dark:text-success-300"
          : "bg-neutral-100 text-neutral-500 dark:bg-neutral-800 dark:text-neutral-400"
      }`}
    >
      {label}
    </span>
  );
}

/**
 * One settings row: what it is, its status, its actions and a labelled on/off switch.
 *
 * The row runs the toggle itself: until `onToggle` settles the switch ignores clicks and says it
 * is unavailable, but stays focusable so keyboard focus is not lost, and a rejection shows
 * `toggleErrorMessage` inside the row. `active` colours the status badge and,
 * unless `toggleChecked` says otherwise, sets the switch position. `toggleDisabled` keeps the
 * switch off-limits for a row that cannot be toggled. The row itself can take focus from code, so
 * focus can land on it even when none of its controls can be used, and `name` is its accessible name.
 */
export function SettingsRow({
  name,
  active,
  statusLabel,
  badges,
  details,
  description,
  toggleLabel,
  toggleChecked,
  toggleDisabled = false,
  onToggle,
  toggleErrorMessage,
  actions,
}: {
  name: string;
  active: boolean;
  statusLabel: string;
  badges?: ReactNode;
  details?: ReactNode;
  description?: ReactNode;
  toggleLabel: string;
  toggleChecked?: boolean;
  toggleDisabled?: boolean;
  onToggle: (checked: boolean) => Promise<void>;
  toggleErrorMessage: (error: unknown, checked: boolean) => string;
  actions: ReactNode;
}) {
  const nameId = useId();
  const [toggling, setToggling] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleToggle = async (checked: boolean) => {
    if (toggling) return;
    setToggling(true);
    setError(null);
    try {
      await onToggle(checked);
    } catch (err) {
      setError(toggleErrorMessage(err, checked));
    } finally {
      setToggling(false);
    }
  };

  return (
    <div
      role="listitem"
      aria-labelledby={nameId}
      tabIndex={-1}
      className="flex flex-col sm:flex-row sm:items-center gap-3 px-4 py-4 border-b border-border last:border-b-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary-600"
    >
      <div className="flex-1 min-w-0">
        <div className="flex flex-wrap items-center gap-2 mb-1">
          <h3 id={nameId} className="font-medium text-foreground truncate">
            {name}
          </h3>
          {badges}
          <StatusBadge active={active} label={statusLabel} />
        </div>
        {details && (
          <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-sm text-muted-foreground">
            {details}
          </div>
        )}
        {description && <p className="text-sm text-muted-foreground">{description}</p>}
        {error && <p className="mt-2 text-sm text-error-600 dark:text-error-400">{error}</p>}
      </div>
      <div className="flex items-center gap-2 shrink-0">
        {actions}
        {/* The switch comes last, so every row's switch lines up whatever actions it has. */}
        <Switch
          checked={toggleChecked ?? active}
          onCheckedChange={handleToggle}
          disabled={toggleDisabled}
          // Busy, not disabled: a disabled control drops keyboard focus to the page body.
          aria-disabled={toggling || undefined}
          className="aria-disabled:cursor-wait aria-disabled:opacity-50"
          aria-label={toggleLabel}
        />
      </div>
    </div>
  );
}
