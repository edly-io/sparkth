import { useEffect, useState } from "react";
import { listUsers, type UserSummary } from "@/core/users/client";
import { MAX_USER_SEARCH_RESULTS, MIN_SEARCH_QUERY_LENGTH } from "@/core/users/constants";
import { SEARCH_DELAY_MS } from "@/lib/search/constants";
import { useDebouncedValue } from "@/lib/search/hooks";

/** Where a users search stands, with the last users it found and the text they were found for. */
interface UserSearchAnswer {
  status: "idle" | "loading" | "loaded" | "failed";
  users: UserSummary[];
  identifier: string;
}

/** A search for users by name, username or email, sent once the typing pauses. */
export function useUserSearch(token: string | null): {
  search: string;
  setSearch: (search: string) => void;
  matching: UserSummary[];
  /** The server has answered for the text now searched. */
  isAnswered: boolean;
  isLoading: boolean;
  /** The search for the text now searched failed. */
  hasFailed: boolean;
} {
  const [search, setSearch] = useState("");
  const [answer, setAnswer] = useState<UserSearchAnswer>({
    status: "idle",
    users: [],
    identifier: "",
  });
  const identifier = search.trim();
  const isSearching = identifier.length >= MIN_SEARCH_QUERY_LENGTH;
  // The identifier searched for: the typed one, once the viewer has stopped typing.
  const searchedIdentifier = useDebouncedValue(identifier, SEARCH_DELAY_MS);

  useEffect(() => {
    if (!token || searchedIdentifier.length < MIN_SEARCH_QUERY_LENGTH) return;
    let active = true;
    // The last users found stay listed until the answer comes.
    setAnswer((current) => ({ ...current, status: "loading" }));
    listUsers(token, { identifier: searchedIdentifier, limit: MAX_USER_SEARCH_RESULTS })
      .then((users) => {
        if (active) setAnswer({ status: "loaded", users, identifier: searchedIdentifier });
      })
      .catch((error: unknown) => {
        console.error("Searching users failed:", error);
        if (active) setAnswer({ status: "failed", users: [], identifier: searchedIdentifier });
      });
    return () => {
      active = false;
    };
  }, [token, searchedIdentifier]);

  return {
    search,
    setSearch,
    matching: isSearching ? answer.users : [],
    isAnswered: answer.status === "loaded" && answer.identifier === identifier,
    isLoading: isSearching && answer.status === "loading",
    hasFailed: answer.status === "failed" && answer.identifier === identifier,
  };
}
