import {
  useState,
  type InputHTMLAttributes,
  type KeyboardEvent,
  type RefObject,
  type SyntheticEvent,
} from "react";

import {
  applySuggestion,
  getActiveWord,
  getSuggestions,
  type QueryQualifier,
  type QuerySuggestion,
} from "@/core/components/ui/QueryFilterBar/queryFilter";
import { useCaret } from "@/core/components/ui/QueryFilterBar/useCaret";

/** The suggestion state behind the bar's input and the event handlers that drive it. */
export interface QuerySuggestions {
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

/**
 * Tracks whether the list is open and which option is active, and turns keys, clicks and typing into edits
 * of the query. Focus stays in the input, which `inputRef` holds, throughout.
 */
export function useQuerySuggestions(
  value: string,
  qualifiers: QueryQualifier[],
  onChange: (value: string) => void,
  inputRef: RefObject<HTMLInputElement | null>,
): QuerySuggestions {
  const caret = useCaret(value, inputRef);
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const word = getActiveWord(value, caret.position);
  const suggestions = getSuggestions(word.text, qualifiers);
  const expanded = open && suggestions.length > 0;

  const choose = (suggestion: QuerySuggestion) => {
    const next = applySuggestion(value, word, suggestion);
    setActiveIndex(-1);
    setOpen(!suggestion.complete);
    if (next.text === value) {
      caret.place(next.caret);
      return;
    }
    caret.placeAfterRender(next.caret);
    onChange(next.text);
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
    caret.placeAfterRender(0);
    onChange("");
    inputRef.current?.focus();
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

  return { suggestions, expanded, activeIndex, choose, clear, handlers };
}
