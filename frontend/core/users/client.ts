import { api, bearer, call, type paths, type Schema } from "@/lib/api";

/** A user's id, name, username and email. */
export type UserSummary = Schema<"UserSummary">;

/** The search text and page to ask for. */
export type UserListQuery = NonNullable<paths["/api/v1/users"]["get"]["parameters"]["query"]>;

/** Searches users by name, username or email and returns the matching users. */
export async function listUsers(token: string, query: UserListQuery): Promise<UserSummary[]> {
  return call<UserSummary[]>(() =>
    api.GET("/api/v1/users", { params: { query }, headers: bearer(token) }),
  );
}
