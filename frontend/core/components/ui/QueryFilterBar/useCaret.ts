import { useLayoutEffect, useRef, useState, type RefObject, type SyntheticEvent } from "react";

/** The input's caret as the bar sees it, and the ways to follow or move it. */
export interface Caret {
  inputRef: RefObject<HTMLInputElement | null>;
  position: number;
  track: (event: SyntheticEvent<HTMLInputElement>) => boolean;
  place: (position: number) => void;
  placeAfterRender: (position: number) => void;
  forget: () => void;
}

/**
 * Follows the input's caret. `track` reads it after the user moves it and says whether it moved. `place` puts
 * it at a position now. `placeAfterRender` puts it there once the new text renders, for a text that is about to
 * change. `forget` drops a pending placement, so the user's own typing always wins.
 */
export function useCaret(value: string): Caret {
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

  const place = (next: number) => {
    setPosition(next);
    inputRef.current?.setSelectionRange(next, next);
  };

  const placeAfterRender = (next: number) => {
    setPosition(next);
    pending.current = next;
  };

  const forget = () => {
    pending.current = null;
  };

  return { inputRef, position, track, place, placeAfterRender, forget };
}
