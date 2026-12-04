"use client";

import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type InputHTMLAttributes,
  type KeyboardEvent,
  type ReactElement,
  type RefObject,
  type SyntheticEvent,
} from "react";
import { Search, X } from "lucide-react";

import { Input } from "@/core/components/ui/Input";
import {
  applySuggestion,
  getActiveWord,
  getSuggestions,
  type QueryQualifier,
  type QuerySuggestion,
} from "@/core/components/ui/queryFilter";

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
}

/** The suggestion state behind the bar's input and the event handlers that drive it. */
interface QuerySuggestions {
  inputRef: RefObject<HTMLInputElement | null>;
  suggestions: QuerySuggestion[];
  expanded: boolean;
  activeIndex: number;
  choose: (suggestion: QuerySuggestion) => void;
  clear: () => void;
  handlers: Pick<
    InputHTMLAttributes<HTMLInputElement>,
    "onChange" | "onSelect" | "onKeyDown" | "onFocus" | "onBlur"
  >;
}

/** The option an arrow key moves to, wrapping at both ends; ArrowUp from no option goes to the last. */
function getNextActiveIndex(key: "ArrowDown" | "ArrowUp", index: number, count: number): number {
  if (key === "ArrowDown") return (index + 1) % count;
  return index <= 0 ? count - 1 : index - 1;
}

/** The DOM id of the option at `index` in the list with id `listboxId`. */
function getOptionId(listboxId: string, index: number): string {
  return `${listboxId}-option-${index}`;
}

/** The input's caret as the bar sees it, and the ways to follow or move it. */
interface Caret {
  inputRef: RefObject<HTMLInputElement | null>;
  position: number;
  track: (event: SyntheticEvent<HTMLInputElement>) => boolean;
  place: (position: number, textChanges: boolean) => void;
  forget: () => void;
}

/**
 * Follows the input's caret. `track` reads it after the user moves it and says whether it moved. `place` puts
 * it at a position now, or once the new text renders when the text is about to change. `forget` drops a
 * pending placement, so the user's own typing always wins.
 */
function useCaret(value: string): Caret {
  const inputRef = useRef<HTMLInputElement>(null);
  const pending = useRef<number | null>(null);
  const [position, setPosition] = useState(value.length);

  useLayoutEffect(() => {
    if (pending.current === null) return;
    inputRef.current?.setSelectionRange(pending.current, pending.current);
    pending.current = null;
  }, [value]);

  const track = (event: SyntheticEvent<HTMLInputElement>) => {
    const next = event.currentTarget.selectionStart ?? event.currentTarget.value.length;
    if (next === position) return false;
    setPosition(next);
    return true;
  };

  const place = (next: number, textChanges: boolean) => {
    setPosition(next);
    if (textChanges) pending.current = next;
    else inputRef.current?.setSelectionRange(next, next);
  };

  const forget = () => {
    pending.current = null;
  };

  return { inputRef, position, track, place, forget };
}

/**
 * Tracks whether the list is open and which option is active, and turns keys, clicks and typing into edits
 * of the query. Focus stays in the input throughout.
 */
function useQuerySuggestions(
  value: string,
  qualifiers: QueryQualifier[],
  onChange: (value: string) => void,
): QuerySuggestions {
  const caret = useCaret(value);
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const word = getActiveWord(value, caret.position);
  const suggestions = getSuggestions(word.text, qualifiers);
  const expanded = open && suggestions.length > 0;

  const choose = (suggestion: QuerySuggestion) => {
    const next = applySuggestion(value, word, suggestion);
    const textChanges = next.text !== value;
    caret.place(next.caret, textChanges);
    setActiveIndex(-1);
    setOpen(!suggestion.complete);
    if (textChanges) onChange(next.text);
  };

  const trackCaret = (event: SyntheticEvent<HTMLInputElement>) => {
    if (caret.track(event)) setActiveIndex(-1);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
      if (suggestions.length > 0) {
        setActiveIndex(getNextActiveIndex(event.key, activeIndex, suggestions.length));
      }
    } else if ((event.key === "Enter" || event.key === "Tab") && expanded && activeIndex >= 0) {
      event.preventDefault();
      choose(suggestions[activeIndex]);
    } else if (event.key === "Escape" && expanded) {
      setOpen(false);
      setActiveIndex(-1);
    }
  };

  const clear = () => {
    caret.place(0, true);
    onChange("");
    caret.inputRef.current?.focus();
  };

  const handlers: QuerySuggestions["handlers"] = {
    onChange: (event) => {
      caret.forget();
      trackCaret(event);
      setActiveIndex(-1);
      setOpen(true);
      onChange(event.target.value);
    },
    onSelect: trackCaret,
    onKeyDown,
    onFocus: () => setOpen(true),
    onBlur: () => {
      setOpen(false);
      setActiveIndex(-1);
    },
  };

  return { inputRef: caret.inputRef, suggestions, expanded, activeIndex, choose, clear, handlers };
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
}: QueryFilterBarProps): ReactElement {
  const listboxId = useId();
  const showCount = value !== "" && resultCount !== undefined;
  const { inputRef, suggestions, expanded, activeIndex, choose, clear, handlers } =
    useQuerySuggestions(value, qualifiers, onChange);

  return (
    <div className="relative w-full max-w-md">
      <Search
        className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
        aria-hidden="true"
      />
      <Input
        ref={inputRef}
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
