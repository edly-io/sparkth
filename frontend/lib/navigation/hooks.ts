import { useSearchParams } from "next/navigation";

/** The whole-number id the query string gives for `name`, or null when it gives none. */
export function useIdParam(name: string): number | null {
  const id = Number(useSearchParams()?.get(name));
  return Number.isInteger(id) && id > 0 ? id : null;
}
