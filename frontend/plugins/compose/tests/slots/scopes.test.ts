import { describe, it, expect } from "vitest";

import { SCOPE_OBJECT_SOURCES } from "@/lib/permissions/slots";
import { mockFetch, sentRequest } from "@/lib/testing/fetch";
import "@/plugins/compose/src/slots/scopes";

describe("Compose's scope object sources", () => {
  it("lists a conversation's owner first, then that owner's conversations by title", async () => {
    const spy = mockFetch({
      conversations: [
        { id: "abc", title: "Week 1 quiz" },
        { id: "def", title: null },
      ],
    });
    const [source] = SCOPE_OBJECT_SOURCES.get("compose") ?? [];

    const objects = await source.listObjects("test-token", "7");

    expect(source).toMatchObject({ scope: "conversation", parent: "user" });
    expect(new URL(sentRequest(spy).url).searchParams.get("owner_id")).toBe("7");
    expect(objects).toEqual([
      { id: "abc", name: "Week 1 quiz" },
      { id: "def", name: "" },
    ]);
  });
});
