import { api, ApiRequestError } from "@/lib/api";
import { MAX_CONVERSATIONS_PER_REQUEST } from "@/plugins/compose/src/constants";
import type {
  ApiConversation,
  ApiMessage,
  ConversationTurnRequestBody,
  ConversationSummary,
  PersistedAttachment,
  UploadedFile,
} from "@/plugins/compose/src/types";

// Most calls here turn an API error into a plain `Error` carrying only its message; the ones whose
// callers act on the HTTP status let `ApiRequestError` through.

// TODO: tighten the signature to `token: string` once every caller has a
// guaranteed-non-null token. The backend rejects "Bearer null" with 401,
// but a literal "null" is still a silent bug magnet for new callers.
function authHeader(token: string | null): { Authorization: string } {
  return { Authorization: `Bearer ${token}` };
}

// Aborts are flow control; ApiRequestError is the middleware's typed failure
// (rethrown for callers that map or branch on it); anything else is transport.
function passOrWrapNetworkError(error: unknown): never {
  if (error instanceof DOMException && error.name === "AbortError") throw error;
  if (error instanceof ApiRequestError) throw error;
  const message = error instanceof Error ? error.message : "Unknown error";
  throw new Error(`Network error: ${message}`);
}

/**
 * Sends one turn and returns the raw response, whose body is the reply's event stream.
 *
 * A turn into an open conversation goes to that conversation's route. A first message names no
 * conversation and starts one.
 */
export async function requestConversationTurnStream(
  token: string | null,
  conversationId: string | null,
  body: ConversationTurnRequestBody,
): Promise<Response> {
  const options = { body, parseAs: "stream" as const, headers: authHeader(token) };
  try {
    const { response } = conversationId
      ? await api.POST("/api/v1/compose/conversations/{conversation_id}/turns", {
          ...options,
          params: { path: { conversation_id: conversationId } },
        })
      : await api.POST("/api/v1/compose/conversations", options);
    return response;
  } catch (error) {
    passOrWrapNetworkError(error);
  }
}

// A 404 means the turn already finished, which is the same outcome the caller wanted.
export async function stopTurn(token: string | null, turnId: string): Promise<void> {
  try {
    await api.POST("/api/v1/compose/turns/{turn_id}/stop", {
      params: { path: { turn_id: turnId } },
      headers: authHeader(token),
    });
  } catch (error) {
    if (error instanceof ApiRequestError && error.status === 404) return;
    passOrWrapNetworkError(error);
  }
}

/** Fetches one chat; rejects with the API error, status included, when the backend refuses it. */
export async function getConversation(
  token: string | null,
  conversationId: string,
  signal?: AbortSignal,
): Promise<ApiConversation> {
  try {
    const { data } = await api.GET("/api/v1/compose/conversations/{conversation_id}", {
      params: { path: { conversation_id: conversationId } },
      headers: authHeader(token),
      signal,
    });
    return data as ApiConversation;
  } catch (error) {
    passOrWrapNetworkError(error);
  }
}

export async function getConversationAttachments(
  token: string | null,
  conversationId: string,
  signal?: AbortSignal,
): Promise<PersistedAttachment[]> {
  try {
    const { data } = await api.GET("/api/v1/compose/conversations/{conversation_id}/attachments", {
      params: { path: { conversation_id: conversationId } },
      headers: authHeader(token),
      signal,
    });
    return data as PersistedAttachment[];
  } catch (error) {
    // Attachment-list failures are non-fatal: the conversation still renders.
    if (error instanceof ApiRequestError) return [];
    passOrWrapNetworkError(error);
  }
}

/** The files uploaded from the computer that a conversation still has; none when they can't be listed. */
export async function getConversationUploadedFiles(
  token: string | null,
  conversationId: string,
  signal?: AbortSignal,
): Promise<UploadedFile[]> {
  try {
    const { data } = await api.GET(
      "/api/v1/compose/conversations/{conversation_id}/uploaded-files",
      {
        params: { path: { conversation_id: conversationId } },
        headers: authHeader(token),
        signal,
      },
    );
    return data as UploadedFile[];
  } catch (error) {
    // Like the documents list, a failure here is non-fatal: the conversation still renders.
    if (error instanceof ApiRequestError) return [];
    passOrWrapNetworkError(error);
  }
}

export async function getLastMessage(
  token: string | null,
  conversationId: string,
  signal?: AbortSignal,
): Promise<ApiMessage | null> {
  try {
    const { data } = await api.GET("/api/v1/compose/conversations/{conversation_id}/last-message", {
      params: { path: { conversation_id: conversationId } },
      headers: authHeader(token),
      signal,
    });
    return data as ApiMessage | null;
  } catch (error) {
    if (error instanceof ApiRequestError) return null;
    passOrWrapNetworkError(error);
  }
}

export async function listConversations(
  token: string | null,
  signal?: AbortSignal,
): Promise<ConversationSummary[]> {
  try {
    const { data } = await api.GET("/api/v1/compose/conversations", {
      headers: authHeader(token),
      signal,
    });
    return data?.conversations ?? [];
  } catch (error) {
    if (error instanceof ApiRequestError) {
      throw new Error(`Failed to load conversations: HTTP ${error.status}`);
    }
    passOrWrapNetworkError(error);
  }
}

/** Lists the conversations of one owner, the newest first. An API error passes through with its status. */
export async function listConversationsOfOwner(
  token: string,
  ownerId: number,
): Promise<ConversationSummary[]> {
  try {
    const { data } = await api.GET("/api/v1/compose/conversations", {
      headers: authHeader(token),
      params: { query: { owner_id: ownerId, limit: MAX_CONVERSATIONS_PER_REQUEST } },
    });
    return data?.conversations ?? [];
  } catch (error) {
    passOrWrapNetworkError(error);
  }
}

export async function attachDocument(
  token: string | null,
  conversationId: string,
  documentId: number,
): Promise<void> {
  try {
    await api.POST("/api/v1/compose/conversations/{conversation_id}/attachments", {
      params: { path: { conversation_id: conversationId } },
      body: { document_id: documentId },
      headers: authHeader(token),
    });
  } catch (error) {
    if (error instanceof ApiRequestError) throw new Error(`HTTP ${error.status}`);
    passOrWrapNetworkError(error);
  }
}

export async function detachDocument(
  token: string | null,
  conversationId: string,
  documentId: number,
): Promise<void> {
  try {
    await api.DELETE("/api/v1/compose/conversations/{conversation_id}/attachments/{document_id}", {
      params: { path: { conversation_id: conversationId, document_id: documentId } },
      headers: authHeader(token),
    });
  } catch (error) {
    if (error instanceof ApiRequestError) throw new Error(`HTTP ${error.status}`);
    passOrWrapNetworkError(error);
  }
}

/** Removes a file uploaded from the computer from a conversation, so the assistant stops using it. */
export async function removeConversationUploadedFile(
  token: string | null,
  conversationId: string,
  fileName: string,
): Promise<void> {
  try {
    await api.DELETE("/api/v1/compose/conversations/{conversation_id}/uploaded-files/{file_name}", {
      params: { path: { conversation_id: conversationId, file_name: fileName } },
      headers: authHeader(token),
    });
  } catch (error) {
    if (error instanceof ApiRequestError) throw new Error(`HTTP ${error.status}`);
    passOrWrapNetworkError(error);
  }
}
