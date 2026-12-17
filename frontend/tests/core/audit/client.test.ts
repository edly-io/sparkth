import { describe, it, expect, vi, beforeEach } from "vitest";

import {
  exportAuditEvents,
  fetchAuditCategories,
  fetchAuditEvent,
  fetchAuditEvents,
  fetchAuditHistory,
} from "@/core/audit/client";
import { AUDIT_OUTCOMES, AUDIT_SOURCES } from "@/core/audit/types";
import { ApiRequestError } from "@/lib/api";

import { mockFetch, sentRequest } from "@/tests/lib/utils";

vi.mock("@/core/auth/tokens", () => ({
  getStoredToken: vi.fn().mockReturnValue(null),
}));

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("fetchAuditEvents", () => {
  it("GETs /api/v1/audit/events with only the filters that are set", async () => {
    const page = { items: [], next_before_id: null };
    const spy = mockFetch(page);

    const result = await fetchAuditEvents(
      "test-token",
      { category: "auth", outcome: "failure", actor_id: "" },
      42,
    );

    const url = new URL(sentRequest(spy).url);
    expect(url.pathname).toBe("/api/v1/audit/events");
    expect(url.searchParams.get("category")).toBe("auth");
    expect(url.searchParams.get("outcome")).toBe("failure");
    expect(url.searchParams.get("before_id")).toBe("42");
    expect(url.searchParams.has("actor_id")).toBe(false);
    expect(sentRequest(spy).headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(page);
  });

  it("propagates an ApiRequestError with its status intact", async () => {
    mockFetch({ detail: "Permission denied" }, 403);

    const error = await fetchAuditEvents("test-token", {}).catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiRequestError);
    expect((error as ApiRequestError).status).toBe(403);
  });
});

describe("fetchAuditHistory", () => {
  it("GETs /api/v1/audit/history for the object, up to `limit` events from before `beforeId`", async () => {
    const page = { items: [], next_before_id: null };
    const spy = mockFetch(page);

    const result = await fetchAuditHistory("test-token", "role", "7", {}, 51, 42);

    const url = new URL(sentRequest(spy).url);
    expect(url.pathname).toBe("/api/v1/audit/history");
    expect(url.searchParams.get("target_type")).toBe("role");
    expect(url.searchParams.get("target_id")).toBe("7");
    expect(url.searchParams.get("limit")).toBe("51");
    expect(url.searchParams.get("before_id")).toBe("42");
    expect(sentRequest(spy).headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(page);
  });

  it("asks for the first page when no `beforeId` is given", async () => {
    const spy = mockFetch({ items: [], next_before_id: null });

    await fetchAuditHistory("test-token", "role", "7", {}, 51);

    const { searchParams } = new URL(sentRequest(spy).url);
    expect(searchParams.has("before_id")).toBe(false);
    expect(searchParams.has("from")).toBe(false);
    expect(searchParams.has("to")).toBe(false);
  });

  it("asks for the events of a period", async () => {
    const spy = mockFetch({ items: [], next_before_id: null });
    const period = { from: "2026-12-01T00:00:00.000Z", to: "2026-12-15T23:59:59.999Z" };

    await fetchAuditHistory("test-token", "role", "7", period, 51);

    const { searchParams } = new URL(sentRequest(spy).url);
    expect(searchParams.get("from")).toBe(period.from);
    expect(searchParams.get("to")).toBe(period.to);
  });
});

describe("fetchAuditEvent", () => {
  it("GETs /api/v1/audit/events/{id}", async () => {
    const record = { id: 42, category: "auth", action: "login" };
    const spy = mockFetch(record);

    const result = await fetchAuditEvent("test-token", 42);

    expect(new URL(sentRequest(spy).url).pathname).toBe("/api/v1/audit/events/42");
    expect(sentRequest(spy).headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(record);
  });
});

describe("fetchAuditCategories", () => {
  it("GETs /api/v1/audit/categories", async () => {
    const spy = mockFetch(["auth", "tool"]);

    const categories = await fetchAuditCategories("test-token");

    expect(new URL(sentRequest(spy).url).pathname).toBe("/api/v1/audit/categories");
    expect(categories).toEqual(["auth", "tool"]);
  });
});

describe("filter choices", () => {
  it("offers every outcome and source the backend accepts", () => {
    expect(AUDIT_OUTCOMES).toEqual(["success", "failure", "denied"]);
    expect(AUDIT_SOURCES).toEqual(["rest", "mcp", "compose", "rag", "cli", "system"]);
  });
});

describe("exportAuditEvents", () => {
  it("GETs the export in the requested format and keeps the server's filename", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response('{"id":1}\n', {
        status: 200,
        headers: {
          "Content-Disposition": 'attachment; filename="audit-events-20261020T101500Z.jsonl"',
        },
      }),
    );

    const { blob, filename } = await exportAuditEvents("test-token", { source: "rest" }, "jsonl");

    const url = new URL(sentRequest(spy).url);
    expect(url.pathname).toBe("/api/v1/audit/events/export");
    expect(url.searchParams.get("format")).toBe("jsonl");
    expect(url.searchParams.get("source")).toBe("rest");
    expect(await blob.text()).toBe('{"id":1}\n');
    expect(filename).toBe("audit-events-20261020T101500Z.jsonl");
  });

  it("falls back to a generic filename when the server names none", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("id\r\n", { status: 200 }));

    const { filename } = await exportAuditEvents("test-token", {}, "csv");

    expect(filename).toBe("audit-events.csv");
  });
});
