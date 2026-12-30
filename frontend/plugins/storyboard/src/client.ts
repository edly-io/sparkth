import { api, ApiRequestError, bearer } from "@/lib/api";
import type { Schema } from "@/lib/api";

/** What came of pasting links: the storyboards attached and the links that were not. */
export type AttachStoryboardsResponse = Schema<"AttachStoryboardsResponse">;

/**
 * Attaches the storyboards that the pasted links point to.
 *
 * A link that cannot be attached comes back in `errors`; it does not fail the call.
 *
 * @param token The signed-in user's access token.
 * @param links The pasted links.
 * @returns The storyboards attached and the links that were not.
 * @throws Error when the server refuses the request; network failures propagate untouched.
 */
export async function attachStoryboards(
  token: string,
  links: string[],
): Promise<AttachStoryboardsResponse> {
  try {
    const { data } = await api.POST("/api/v1/storyboard/documents", {
      body: { links },
      headers: bearer(token),
    });
    return data as AttachStoryboardsResponse;
  } catch (error) {
    if (error instanceof ApiRequestError) {
      const message = `Failed to attach storyboards: ${error.message}`;
      console.error(message);
      throw new Error(message);
    }
    throw error;
  }
}
