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

/** A proposed change set as the author reviews it, with how its blocks stand once it is applied. */
export type ChangeSetPreview = Schema<"ChangeSetPreview">;

/**
 * Loads a proposed change set to preview before the author approves it.
 *
 * @param token The signed-in user's access token.
 * @param changeSetId The change set to load.
 * @returns The change set with its flags, and its course key and block statuses once applied.
 * @throws Error when the server refuses the request; network failures propagate untouched.
 */
export async function getChangeSet(token: string, changeSetId: number): Promise<ChangeSetPreview> {
  try {
    const { data } = await api.GET("/api/v1/storyboard/change-sets/{change_set_id}", {
      params: { path: { change_set_id: changeSetId } },
      headers: bearer(token),
    });
    return data as ChangeSetPreview;
  } catch (error) {
    if (error instanceof ApiRequestError) {
      const message = `Failed to load the change set: ${error.message}`;
      console.error(message);
      throw new Error(message);
    }
    throw error;
  }
}
