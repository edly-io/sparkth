import { describe, it, expect, vi, beforeEach } from "vitest";

import { listUsers } from "@/core/users/client";

import { mockFetch, sentRequest } from "@/tests/lib/utils";

vi.mock("@/core/auth/tokens", () => ({
  getStoredToken: vi.fn().mockReturnValue(null),
}));

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("listUsers", () => {
  it("GETs /api/v1/users with the search text and returns the users", async () => {
    const users = [{ id: 17, name: "Sara Ahmed", username: "sara", email: "sara@example.com" }];
    const spy = mockFetch(users);

    const result = await listUsers("test-token", { identifier: "sar", limit: 20 });

    const request = sentRequest(spy);
    const url = new URL(request.url);
    expect(request.method).toBe("GET");
    expect(url.pathname).toBe("/api/v1/users");
    expect(url.searchParams.get("identifier")).toBe("sar");
    expect(url.searchParams.get("limit")).toBe("20");
    expect(request.headers.get("authorization")).toBe("Bearer test-token");
    expect(result).toEqual(users);
  });
});
