import { describe, it, expect } from "vitest";

import { PLUGIN_PERMISSION_SCOPES, type ChildPluginPermissionScope } from "@/lib/permissions/slots";
import { mockFetch, sentRequest } from "@/lib/testing/fetch";
import "@/plugins/compose/src/slots/scopes";

describe("Compose's permission scopes", () => {
  it("registers conversation under its owner, and lists that owner's conversations by title", async () => {
    const spy = mockFetch({
      conversations: [
        { id: "abc", title: "Week 1 quiz" },
        { id: "def", title: null },
      ],
    });
    const [scope] = PLUGIN_PERMISSION_SCOPES.get("compose") as ChildPluginPermissionScope[];

    const objects = await scope.listObjects("test-token", "7");

    expect(scope).toMatchObject({ name: "conversation", parent: "user" });
    expect(new URL(sentRequest(spy).url).searchParams.get("owner_id")).toBe("7");
    expect(objects).toEqual([
      { id: "abc", name: "Week 1 quiz" },
      { id: "def", name: "" },
    ]);
  });
});
