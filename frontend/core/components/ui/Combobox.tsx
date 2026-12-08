"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { ChevronDown, Search } from "lucide-react";
import { twMerge } from "tailwind-merge";
import { Input } from "@/core/components/ui/Input";
import { Label } from "@/core/components/ui/Label";

interface ComboboxProps<T> {
  /** The visible label of the search box. */
  label: string;
  /** The name screen readers give the list. */
  listLabel: string;
  placeholder: string;
  /** The text in the search box. */
  search: string;
  onSearchChange: (search: string) => void;
  /** The options listed while the list is open. */
  options: readonly T[];
  getOptionKey: (option: T) => string | number;
  renderOption: (option: T) => ReactNode;
  onChoose: (option: T) => void;
  /** Marks the options already chosen; they are listed as selected and cannot be chosen again. */
  isOptionSelected?: (option: T) => boolean;
  /** Text shown at the end of each option already chosen, such as "Added". */
  selectedLabel?: string;
  /** Keeps the list open after a choice, so several options can be chosen. */
  multiple?: boolean;
  /** Adds a button with this label that clears the search and lists every option. */
  showAllLabel?: string;
  /** Text under the search box that screen readers read with it. */
  description?: ReactNode;
  /** Said under the search box when something is typed but no option is listed. */
  emptyMessage?: string;
  maxLength?: number;
  inputRef?: RefObject<HTMLInputElement | null>;
}

/** The id of the option at `index` in the list of the combobox whose id is `comboboxId`. */
function getOptionId(comboboxId: string, index: number): string {
  return `${comboboxId}-option-${index}`;
}

/** A search box with a list of options under it to choose from, by mouse or keyboard. */
export function Combobox<T>({
  label,
  listLabel,
  placeholder,
  search,
  onSearchChange,
  options,
  getOptionKey,
  renderOption,
  onChoose,
  isOptionSelected = () => false,
  selectedLabel,
  multiple = false,
  showAllLabel,
  description,
  emptyMessage,
  maxLength,
  inputRef,
}: ComboboxProps<T>) {
  const ownInput = useRef<HTMLInputElement>(null);
  const input = inputRef ?? ownInput;
  const id = useId();
  const searchId = `${id}-search`;
  const listId = `${id}-list`;
  const descriptionId = `${id}-description`;
  const [isOpen, setIsOpen] = useState(false);
  const shown = isOpen ? options : [];
  const [activeIndex, setActiveIndex] = useState(-1);
  const [highlightedList, setHighlightedList] = useState(shown);

  // A list with different options starts again with nothing highlighted; the same options rebuilt
  // on a render keep the highlight.
  const isSameList =
    shown.length === highlightedList.length &&
    shown.every((option, index) => option === highlightedList[index]);
  if (!isSameList) {
    setHighlightedList(shown);
    setActiveIndex(-1);
  }

  // Focus stays in the search box, so the browser does not scroll the highlighted option itself.
  useEffect(() => {
    if (activeIndex >= 0) {
      document.getElementById(getOptionId(id, activeIndex))?.scrollIntoView({ block: "nearest" });
    }
  }, [id, activeIndex]);

  const chooseOption = (option: T) => {
    if (isOptionSelected(option)) return;
    onChoose(option);
    if (!multiple) setIsOpen(false);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        if (isOpen) {
          setActiveIndex((index) => Math.min(index + 1, shown.length - 1));
        } else {
          setIsOpen(true);
        }
        break;
      case "ArrowUp":
        event.preventDefault();
        if (isOpen) {
          setActiveIndex((index) => (index < 0 ? shown.length - 1 : Math.max(index - 1, 0)));
        } else {
          setIsOpen(true);
        }
        break;
      case "Enter":
        if (shown[activeIndex] !== undefined) {
          event.preventDefault();
          chooseOption(shown[activeIndex]);
        }
        break;
      case "Escape":
        // The browser would otherwise clear the search box.
        event.preventDefault();
        setIsOpen(false);
        break;
    }
  };

  const isExpanded = shown.length > 0;
  return (
    <div className="space-y-2">
      <Label htmlFor={searchId}>{label}</Label>
      <div className="relative">
        <Search
          className="pointer-events-none absolute left-3 top-1/2 h-[18px] w-[18px] -translate-y-1/2 text-muted-foreground"
          aria-hidden="true"
        />
        <Input
          ref={input}
          id={searchId}
          type="search"
          role="combobox"
          aria-expanded={isExpanded}
          aria-controls={isExpanded ? listId : undefined}
          aria-autocomplete="list"
          aria-activedescendant={activeIndex >= 0 ? getOptionId(id, activeIndex) : undefined}
          aria-describedby={description ? descriptionId : undefined}
          autoComplete="off"
          placeholder={placeholder}
          value={search}
          maxLength={maxLength}
          onChange={(event) => {
            onSearchChange(event.target.value);
            setIsOpen(true);
          }}
          onKeyDown={onKeyDown}
          onFocus={() => setIsOpen(true)}
          // A click in a box that already has the focus fires no focus event.
          onClick={() => setIsOpen(true)}
          onBlur={() => setIsOpen(false)}
          className={twMerge(
            "h-11 border py-0 pl-10 pr-3 text-[15px] focus:ring-4 focus:ring-primary-50",
            showAllLabel && "pr-11",
          )}
        />
        {showAllLabel && (
          <button
            type="button"
            aria-label={showAllLabel}
            aria-expanded={isExpanded}
            aria-controls={isExpanded ? listId : undefined}
            // Keeps focus in the search box if it is there already.
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => {
              // A list narrowed by the search is not all of it, so the click shows everything.
              const isShowingAll = isExpanded && search === "";
              if (!isShowingAll) onSearchChange("");
              input.current?.focus();
              setIsOpen(!isShowingAll);
            }}
            className="absolute right-1 top-1/2 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground hover:bg-surface-variant"
          >
            <ChevronDown className="h-4 w-4" aria-hidden="true" />
          </button>
        )}
        {isExpanded && (
          <ul
            id={listId}
            role="listbox"
            aria-label={listLabel}
            aria-multiselectable={multiple || undefined}
            className="absolute z-10 mt-1 max-h-80 w-full overflow-y-auto rounded-lg border border-border bg-card p-1 shadow-lg"
          >
            {shown.map((option, index) => (
              <li
                key={getOptionKey(option)}
                id={getOptionId(id, index)}
                role="option"
                aria-selected={isOptionSelected(option)}
                // Keeps focus in the search box while the click chooses the option.
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => chooseOption(option)}
                className={twMerge(
                  "flex cursor-pointer items-center gap-3 rounded-md px-2.5 py-2 hover:bg-primary-50/60",
                  index === activeIndex && "bg-primary-50",
                  isOptionSelected(option) && "cursor-default opacity-60",
                )}
              >
                <span className="min-w-0 flex-1">{renderOption(option)}</span>
                {selectedLabel && isOptionSelected(option) && (
                  <span className="text-[13px] text-muted-foreground">{selectedLabel}</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      {/* Always rendered, so screen readers announce the message when it appears. */}
      <p role="status" className="text-sm text-muted-foreground empty:hidden">
        {search.trim() && options.length === 0 ? emptyMessage : null}
      </p>
      {description && (
        <p id={descriptionId} className="text-[13px] text-muted-foreground">
          {description}
        </p>
      )}
    </div>
  );
}
