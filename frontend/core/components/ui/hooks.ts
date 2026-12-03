import { useState } from "react";

/**
 * The search text of a combobox over options already loaded, and the options whose text contains it,
 * ignoring case and spaces around the search.
 */
export function useOptionFilter<T>(
  options: readonly T[],
  getText: (option: T) => string,
): { search: string; setSearch: (search: string) => void; matching: T[] } {
  const [search, setSearch] = useState("");
  const searchText = search.trim().toLocaleLowerCase();
  const matching = options.filter((option) =>
    getText(option).toLocaleLowerCase().includes(searchText),
  );
  return { search, setSearch, matching };
}
