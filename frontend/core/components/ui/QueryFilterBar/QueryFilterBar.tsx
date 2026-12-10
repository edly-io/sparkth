"use client";

import { useId, useRef, type ReactElement, type RefObject } from "react";
import { Search, X } from "lucide-react";

import { Input } from "@/core/components/ui/Input";
import type {
  QueryQualifier,
  QuerySuggestion,
} from "@/core/components/ui/QueryFilterBar/queryFilter";
import { useQuerySuggestions } from "@/core/components/ui/QueryFilterBar/useQuerySuggestions";

/** What the filter bar shows and edits; every visible string comes from the caller. */
export interface QueryFilterBarProps {
  value: string;
  onChange: (value: string) => void;
  qualifiers: QueryQualifier[];
  label: string;
  placeholder?: string;
  clearLabel: string;
  suggestionsLabel: string;
  /** How many results the text matches, shown in a pill beside the clear button while the box holds text. */
  resultCount?: number;
  /** Receives the bar's input, so the caller can move focus to it. */
  inputRef?: RefObject<HTMLInputElement | null>;
}

/** The DOM id of the option at `index` in the list with id `listboxId`. */
function getOptionId(listboxId: string, index: number): string {
  return `${listboxId}-option-${index}`;
}

/** The list of suggestions under the bar; a click inserts the option without taking focus from the input. */
function QuerySuggestionList({
  id,
  label,
  suggestions,
  activeIndex,
  onChoose,
}: {
  id: string;
  label: string;
  suggestions: QuerySuggestion[];
  activeIndex: number;
  onChoose: (suggestion: QuerySuggestion) => void;
}): ReactElement {
  return (
    <ul
      id={id}
      role="listbox"
      aria-label={label}
      className="absolute z-10 mt-1 w-full overflow-hidden rounded-lg border border-border bg-card py-1 shadow-lg"
    >
      {suggestions.map((suggestion, index) => {
        const active = index === activeIndex;
        return (
          <li
            key={suggestion.token}
            id={getOptionId(id, index)}
            role="option"
            aria-selected={active}
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => onChoose(suggestion)}
            className={`flex cursor-pointer items-center justify-between gap-3 px-3 py-1.5 text-sm ${
              active
                ? "bg-primary-600 text-white"
                : "text-foreground hover:bg-neutral-100 dark:hover:bg-neutral-800"
            }`}
          >
            <span className="font-mono">{suggestion.token}</span>
            <span className={active ? "text-white/80" : "text-muted-foreground"}>
              {suggestion.description}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * A GitHub-style filter box: free words plus `key:value` qualifiers, with a list of the keys and values that
 * could complete the word at the caret. Arrow keys move through the list, Enter or Tab inserts the active
 * option, a click inserts the one clicked, and Escape closes it. While the box holds text, a clear button empties
 * it and a read-only pill before the button shows `resultCount`. The pill is hidden from screen readers, so the
 * caller announces the count. The bar only edits the text; the caller parses and applies it.
 */
export function QueryFilterBar({
  value,
  onChange,
  qualifiers,
  label,
  placeholder,
  clearLabel,
  suggestionsLabel,
  resultCount,
  inputRef,
}: QueryFilterBarProps): ReactElement {
  const listboxId = useId();
  const ownInputRef = useRef<HTMLInputElement>(null);
  const input = inputRef ?? ownInputRef;
  const showCount = value !== "" && resultCount !== undefined;
  const { suggestions, expanded, activeIndex, choose, clear, handlers } = useQuerySuggestions(
    value,
    qualifiers,
    onChange,
    input,
  );

  return (
    <div className="relative w-full max-w-md">
      <Search
        className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
        aria-hidden="true"
      />
      <Input
        ref={input}
        type="text"
        role="combobox"
        aria-label={label}
        aria-expanded={expanded}
        aria-controls={listboxId}
        aria-autocomplete="list"
        aria-activedescendant={
          expanded && activeIndex >= 0 ? getOptionId(listboxId, activeIndex) : undefined
        }
        autoComplete="off"
        spellCheck={false}
        placeholder={placeholder}
        value={value}
        {...handlers}
        className={`border pl-9 py-1.5 text-sm ${showCount ? "pr-24" : "pr-9"}`}
      />
      {value && (
        <div className="absolute right-2 top-1/2 flex -translate-y-1/2 items-center gap-1">
          {showCount && (
            <span
              aria-hidden="true"
              className="rounded-full bg-neutral-100 px-2 py-0.5 text-xs font-medium tabular-nums text-neutral-500 dark:bg-neutral-800 dark:text-neutral-400"
            >
              {resultCount}
            </span>
          )}
          <button
            type="button"
            aria-label={clearLabel}
            onClick={clear}
            className="rounded p-1 text-muted-foreground hover:text-foreground"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      )}
      {expanded && (
        <QuerySuggestionList
          id={listboxId}
          label={suggestionsLabel}
          suggestions={suggestions}
          activeIndex={activeIndex}
          onChoose={choose}
        />
      )}
    </div>
  );
}
