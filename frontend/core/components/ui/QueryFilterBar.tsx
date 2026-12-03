"use client";

import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactElement,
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

/** What a {@link QueryFilterBar} shows and edits; every visible string comes from the caller. */
export interface QueryFilterBarProps {
  value: string;
  onChange: (value: string) => void;
  qualifiers: QueryQualifier[];
  label: string;
  placeholder?: string;
  clearLabel: string;
  suggestionsLabel: string;
}

/** The option an arrow key moves to, wrapping at both ends; ArrowUp from no option goes to the last. */
function getNextActiveIndex(key: "ArrowDown" | "ArrowUp", index: number, count: number): number {
  if (key === "ArrowDown") return (index + 1) % count;
  return index <= 0 ? count - 1 : index - 1;
}

/**
 * A GitHub-style filter box: free words plus `key:value` qualifiers, with a list of the keys and values that
 * could complete the word at the caret. Arrow keys move through the list, Enter or Tab inserts the active
 * option, a click inserts the one clicked, and Escape closes it; focus stays in the input throughout. A clear
 * button empties the box while it holds text. The bar only edits the text; the caller parses and applies it.
 */
export function QueryFilterBar({
  value,
  onChange,
  qualifiers,
  label,
  placeholder,
  clearLabel,
  suggestionsLabel,
}: QueryFilterBarProps): ReactElement {
  const listboxId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const pendingCaret = useRef<number | null>(null);
  const [caret, setCaret] = useState(value.length);
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);

  const word = getActiveWord(value, caret);
  const suggestions = getSuggestions(word.text, qualifiers);
  const expanded = open && suggestions.length > 0;
  const optionId = (index: number) => `${listboxId}-option-${index}`;

  // After an insert, put the caret where the inserted text ends.
  useLayoutEffect(() => {
    if (pendingCaret.current === null) return;
    inputRef.current?.setSelectionRange(pendingCaret.current, pendingCaret.current);
    pendingCaret.current = null;
  }, [value]);

  const choose = (suggestion: QuerySuggestion) => {
    const next = applySuggestion(value, word, suggestion);
    pendingCaret.current = next.caret;
    setCaret(next.caret);
    setActiveIndex(-1);
    setOpen(!suggestion.complete);
    onChange(next.text);
  };

  const trackCaret = (event: SyntheticEvent<HTMLInputElement>) => {
    const position = event.currentTarget.selectionStart ?? event.currentTarget.value.length;
    if (position === caret) return;
    setCaret(position);
    setActiveIndex(-1);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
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
    onChange("");
    setCaret(0);
    inputRef.current?.focus();
  };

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
        aria-activedescendant={expanded && activeIndex >= 0 ? optionId(activeIndex) : undefined}
        autoComplete="off"
        spellCheck={false}
        placeholder={placeholder}
        value={value}
        onChange={(event) => {
          trackCaret(event);
          setActiveIndex(-1);
          setOpen(true);
          onChange(event.target.value);
        }}
        onSelect={trackCaret}
        onKeyDown={handleKeyDown}
        onFocus={() => setOpen(true)}
        onBlur={() => {
          setOpen(false);
          setActiveIndex(-1);
        }}
        className="border pl-9 pr-9 py-1.5 text-sm"
      />
      {value && (
        <button
          type="button"
          aria-label={clearLabel}
          onClick={clear}
          className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-muted-foreground hover:text-foreground"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      )}
      {expanded && (
        <ul
          id={listboxId}
          role="listbox"
          aria-label={suggestionsLabel}
          className="absolute z-10 mt-1 w-full overflow-hidden rounded-lg border border-border bg-card py-1 shadow-lg"
        >
          {suggestions.map((suggestion, index) => (
            <li
              key={suggestion.token}
              id={optionId(index)}
              role="option"
              aria-selected={index === activeIndex}
              // Keep focus in the input so the click inserts instead of closing the list.
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => choose(suggestion)}
              className={`flex cursor-pointer items-center justify-between gap-3 px-3 py-1.5 text-sm ${
                index === activeIndex ? "bg-surface-variant" : ""
              }`}
            >
              <span className="font-mono text-foreground">{suggestion.token}</span>
              <span className="text-muted-foreground">{suggestion.description}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
