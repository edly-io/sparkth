import { describe, it, expect, vi, beforeEach } from "vitest";
import { mockFetch, sentRequest } from "@/lib/testing/fetch";
import { attachStoryboards, getChangeSet } from "@/plugins/storyboard/src/client";

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("attachStoryboards", () => {
  it("POSTs the links to the attach route with the bearer token", async () => {
    const spy = mockFetch({ documents: [], errors: [] });

    await attachStoryboards("tok", ["https://docs.google.com/document/d/x/edit"]);

    const request = sentRequest(spy);
    expect(request.method).toBe("POST");
    expect(new URL(request.url).pathname).toBe("/api/v1/storyboard/documents");
    expect(request.headers.get("Authorization")).toBe("Bearer tok");
    expect(await request.json()).toEqual({ links: ["https://docs.google.com/document/d/x/edit"] });
  });

  it("returns the documents and the per-link errors", async () => {
    const body = {
      documents: [{ id: 1, name: "Plan", source: "storyboard" }],
      errors: [{ link: "https://x.test", error: "not_recognised", readers: ["Google Docs"] }],
    };
    mockFetch(body);

    expect(await attachStoryboards("tok", ["a"])).toEqual(body);
  });

  it("throws a plain Error with the backend detail", async () => {
    mockFetch({ detail: "Not allowed to attach storyboards" }, 403);
    vi.spyOn(console, "error").mockImplementation(() => {});

    const failure = await attachStoryboards("tok", ["a"]).catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(Error);
    expect((failure as Error).message).toContain("Failed to attach storyboards");
    expect((failure as Error).message).toContain("Not allowed to attach storyboards");
  });

  it("lets a network failure propagate untouched", async () => {
    const networkError = new TypeError("Failed to fetch");
    vi.spyOn(globalThis, "fetch").mockRejectedValue(networkError);

    await expect(attachStoryboards("tok", ["a"])).rejects.toBe(networkError);
  });
});

describe("getChangeSet", () => {
  it("GETs the change set with the bearer token", async () => {
    const spy = mockFetch({ id: 7, destination_lms: "Open edX" });

    const preview = await getChangeSet("tok", 7);

    const request = sentRequest(spy);
    expect(request.method).toBe("GET");
    expect(new URL(request.url).pathname).toBe("/api/v1/storyboard/change-sets/7");
    expect(request.headers.get("Authorization")).toBe("Bearer tok");
    expect(preview).toEqual({ id: 7, destination_lms: "Open edX" });
  });

  it("throws a plain Error with the backend detail", async () => {
    mockFetch({ detail: "Change set not found" }, 404);
    vi.spyOn(console, "error").mockImplementation(() => {});

    const failure = await getChangeSet("tok", 7).catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(Error);
    expect((failure as Error).message).toContain("Failed to load the change set");
    expect((failure as Error).message).toContain("Change set not found");
  });

  it("lets a network failure propagate untouched", async () => {
    const networkError = new TypeError("Failed to fetch");
    vi.spyOn(globalThis, "fetch").mockRejectedValue(networkError);

    await expect(getChangeSet("tok", 7)).rejects.toBe(networkError);
  });
});
