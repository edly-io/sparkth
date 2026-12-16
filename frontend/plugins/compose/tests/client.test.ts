import { describe, it, expect, vi, beforeEach } from "vitest";

import { ApiRequestError } from "@/lib/api";
import {
  attachDocument,
  detachDocument,
  getConversation,
  getConversationAttachments,
  getConversationUploadedFiles,
  getLastMessage,
  listConversations,
  listConversationsOfOwner,
  removeConversationUploadedFile,
  requestConversationTurnStream,
} from "@/plugins/compose/src/client";
import type { ConversationTurnRequestBody } from "@/plugins/compose/src/types";

const TOKEN = "test-token";

const TURN_BODY: ConversationTurnRequestBody = {
  llm_config_id: 7,
  messages: [{ role: "user", content: "hi" }],
  stream: true,
  temperature: 0.7,
};

function mockFetch(body: unknown, status = 200) {
  const response =
    status === 204
      ? new Response(null, { status })
      : new Response(typeof body === "string" ? body : JSON.stringify(body), { status });
  return vi.spyOn(globalThis, "fetch").mockResolvedValue(response);
}

function sentRequest(spy: ReturnType<typeof mockFetch>): Request {
  return spy.mock.calls[0][0] as Request;
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("requestConversationTurnStream", () => {
  it("POSTs a turn into a conversation to that conversation's route", async () => {
    const spy = mockFetch("data: {}\n\n");

    await requestConversationTurnStream(TOKEN, "conv-1", TURN_BODY);

    const request = sentRequest(spy);
    expect(new URL(request.url).pathname).toBe("/api/v1/compose/conversations/conv-1/turns");
    expect(request.method).toBe("POST");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    await expect(request.clone().json()).resolves.toEqual(TURN_BODY);
  });

  it("POSTs a first message to /api/v1/compose/conversations and returns the raw Response", async () => {
    const spy = mockFetch("data: {}\n\n");

    const res = await requestConversationTurnStream(TOKEN, null, TURN_BODY);

    const request = sentRequest(spy);
    expect(new URL(request.url).pathname).toBe("/api/v1/compose/conversations");
    expect(request.method).toBe("POST");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    const sentBody = await request.clone().json();
    expect(sentBody).toEqual(TURN_BODY);
    expect(res.status).toBe(200);
    await expect(res.text()).resolves.toBe("data: {}\n\n");
  });

  it("throws ApiRequestError carrying status and detail on non-ok responses", async () => {
    mockFetch({ detail: "No AI Key found for the current user." }, 404);

    const error = await requestConversationTurnStream(TOKEN, null, TURN_BODY).catch(
      (e: unknown) => e,
    );

    expect(error).toBeInstanceOf(ApiRequestError);
    expect((error as ApiRequestError).status).toBe(404);
    expect((error as ApiRequestError).message).toBe("No AI Key found for the current user.");
  });

  it("wraps a network failure into a readable Error", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));

    await expect(requestConversationTurnStream(TOKEN, null, TURN_BODY)).rejects.toThrow(
      /Network error.*Failed to fetch/,
    );
  });
});

describe("getConversation", () => {
  it("GETs the conversation and returns the parsed body", async () => {
    const conversation = { id: "abc", messages: [] };
    const spy = mockFetch(conversation);
    const controller = new AbortController();

    const result = await getConversation(TOKEN, "abc", controller.signal);

    const request = sentRequest(spy);
    expect(new URL(request.url).pathname).toBe("/api/v1/compose/conversations/abc");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(conversation);
  });

  it("rejects with the API error and its status", async () => {
    mockFetch({ detail: "missing" }, 404);

    await expect(getConversation(TOKEN, "missing")).rejects.toMatchObject({ status: 404 });
  });

  it("sends a literal Bearer null header when the token is null (legacy behavior)", async () => {
    const spy = mockFetch({ id: "abc", messages: [] });

    await getConversation(null, "abc");

    expect(sentRequest(spy).headers.get("authorization")).toBe("Bearer null");
  });
});

describe("getConversationAttachments", () => {
  it("GETs the attachments list", async () => {
    const files = [{ id: 1, name: "doc.pdf", size: 10 }];
    const spy = mockFetch(files);
    const controller = new AbortController();

    const result = await getConversationAttachments(TOKEN, "abc", controller.signal);

    const request = sentRequest(spy);
    expect(new URL(request.url).pathname).toBe("/api/v1/compose/conversations/abc/attachments");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(files);
  });

  it("returns an empty list on non-ok response (non-fatal)", async () => {
    mockFetch({ detail: "boom" }, 500);

    await expect(getConversationAttachments(TOKEN, "abc")).resolves.toEqual([]);
  });
});

describe("getConversationUploadedFiles", () => {
  it("GETs the files uploaded from the computer", async () => {
    const files = [{ name: "notes.txt", size: 6 }];
    const spy = mockFetch(files);
    const controller = new AbortController();

    const result = await getConversationUploadedFiles(TOKEN, "abc", controller.signal);

    const request = sentRequest(spy);
    expect(new URL(request.url).pathname).toBe("/api/v1/compose/conversations/abc/uploaded-files");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(files);
  });

  it("returns an empty list on non-ok response (non-fatal)", async () => {
    mockFetch({ detail: "boom" }, 500);

    await expect(getConversationUploadedFiles(TOKEN, "abc")).resolves.toEqual([]);
  });
});

describe("removeConversationUploadedFile", () => {
  it("DELETEs the uploaded file by its name", async () => {
    const spy = mockFetch(null, 204);

    await removeConversationUploadedFile(TOKEN, "abc", "week 1.txt");

    const request = sentRequest(spy);
    expect(new URL(request.url).pathname).toBe(
      "/api/v1/compose/conversations/abc/uploaded-files/week%201.txt",
    );
    expect(request.method).toBe("DELETE");
  });

  it("throws on non-ok response", async () => {
    mockFetch({ detail: "boom" }, 500);

    await expect(removeConversationUploadedFile(TOKEN, "abc", "notes.txt")).rejects.toThrow(
      "HTTP 500",
    );
  });
});

describe("getLastMessage", () => {
  it("GETs the last message", async () => {
    const message = { id: 5, role: "assistant", content: "done" };
    const spy = mockFetch(message);
    const controller = new AbortController();

    const result = await getLastMessage(TOKEN, "abc", controller.signal);

    const request = sentRequest(spy);
    expect(new URL(request.url).pathname).toBe("/api/v1/compose/conversations/abc/last-message");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(message);
  });

  it("returns null on non-ok response (caller keeps polling)", async () => {
    mockFetch({ detail: "boom" }, 500);

    await expect(getLastMessage(TOKEN, "abc")).resolves.toBeNull();
  });
});

describe("listConversations", () => {
  it("GETs the conversations list and unwraps the envelope", async () => {
    const conversations = [{ id: "abc", title: "T", message_count: 1 }];
    const spy = mockFetch({ conversations });
    const controller = new AbortController();

    const result = await listConversations(TOKEN, controller.signal);

    const request = sentRequest(spy);
    expect(new URL(request.url).pathname).toBe("/api/v1/compose/conversations");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(conversations);
  });

  it("returns an empty list when the envelope is missing", async () => {
    mockFetch({});

    await expect(listConversations(TOKEN)).resolves.toEqual([]);
  });

  it("throws with the status code on non-ok response", async () => {
    mockFetch({ detail: "boom" }, 500);

    await expect(listConversations(TOKEN)).rejects.toThrow(
      "Failed to load conversations: HTTP 500",
    );
  });
});

describe("listConversationsOfOwner", () => {
  it("GETs up to 200 of the owner's conversations", async () => {
    const conversations = [{ id: "abc", title: "T", message_count: 1 }];
    const spy = mockFetch({ conversations });

    const result = await listConversationsOfOwner(TOKEN, 7);

    const url = new URL(sentRequest(spy).url);
    expect(url.pathname).toBe("/api/v1/compose/conversations");
    expect(url.searchParams.get("owner_id")).toBe("7");
    expect(url.searchParams.get("limit")).toBe("200");
    expect(result).toEqual(conversations);
  });

  it("lets the API's error through, so the caller can read its status", async () => {
    mockFetch({ detail: "Forbidden" }, 403);

    await expect(listConversationsOfOwner(TOKEN, 7)).rejects.toMatchObject({ status: 403 });
  });
});

describe("attachDocument", () => {
  it("POSTs the document id", async () => {
    const spy = mockFetch({ id: 1, conversation_id: 2, document_id: 42, attached_at: "now" });

    await attachDocument(TOKEN, "abc", 42);

    const request = sentRequest(spy);
    expect(new URL(request.url).pathname).toBe("/api/v1/compose/conversations/abc/attachments");
    expect(request.method).toBe("POST");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    await expect(request.clone().json()).resolves.toEqual({ document_id: 42 });
  });

  it("throws on non-ok response", async () => {
    mockFetch({ detail: "boom" }, 500);

    await expect(attachDocument(TOKEN, "abc", 42)).rejects.toThrow("HTTP 500");
  });
});

describe("detachDocument", () => {
  it("DELETEs the attachment", async () => {
    const spy = mockFetch(null, 204);

    await detachDocument(TOKEN, "abc", 42);

    const request = sentRequest(spy);
    expect(new URL(request.url).pathname).toBe("/api/v1/compose/conversations/abc/attachments/42");
    expect(request.method).toBe("DELETE");
  });

  it("throws on non-ok response", async () => {
    mockFetch({ detail: "missing" }, 404);

    await expect(detachDocument(TOKEN, "abc", 42)).rejects.toThrow("HTTP 404");
  });
});

describe("network error handling", () => {
  it("wraps a network failure into a readable Error", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));

    await expect(getConversation(TOKEN, "abc")).rejects.toThrow(/Network error.*Failed to fetch/);
  });

  it("lets AbortError pass through unchanged", async () => {
    const abortError = new DOMException("aborted", "AbortError");
    vi.spyOn(globalThis, "fetch").mockRejectedValue(abortError);

    await expect(listConversations(TOKEN)).rejects.toBe(abortError);
  });
});
