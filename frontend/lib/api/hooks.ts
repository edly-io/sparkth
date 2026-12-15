import { useCallback, useEffect, useState } from "react";
import { ApiRequestError, isNotFoundError } from "@/lib/api/errors";

/** Where loading one item stands: "missing" when there is no such item to show. */
export type LoadByIdState<T> =
  | { status: "loading" | "missing" | "failed" }
  | { status: "loaded"; value: T };

/**
 * Loads the item `id` with `load` and the signed-in user's `token`, again whenever either changes.
 * The item is missing when `id` is null, when it does not exist and when the user may not read it;
 * any other failure is logged. `update` changes the loaded item, after a save for instance.
 * Pass a `load` that stays the same between renders, such as a client function.
 */
export function useLoadById<T>(
  token: string | null,
  id: number | null,
  load: (token: string, id: number) => Promise<T>,
): { state: LoadByIdState<T>; update: (next: (value: T) => T) => void } {
  const [state, setState] = useState<LoadByIdState<T>>({ status: "loading" });

  useEffect(() => {
    if (id === null) {
      setState({ status: "missing" });
      return;
    }
    setState({ status: "loading" });
    if (!token) return;
    let active = true;
    load(token, id)
      .then((value) => {
        if (active) setState({ status: "loaded", value });
      })
      .catch((error: unknown) => {
        if (!active) return;
        const refused = error instanceof ApiRequestError && error.status === 403;
        if (isNotFoundError(error) || refused) {
          setState({ status: "missing" });
          return;
        }
        console.error("Loading the item failed:", error);
        setState({ status: "failed" });
      });
    return () => {
      active = false;
    };
  }, [token, id, load]);

  const update = useCallback(
    (next: (value: T) => T) =>
      setState((current) =>
        current.status === "loaded" ? { status: "loaded", value: next(current.value) } : current,
      ),
    [],
  );

  return { state, update };
}
