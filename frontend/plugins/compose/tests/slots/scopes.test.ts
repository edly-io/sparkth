import { renderHook, screen } from "@testing-library/react";
import { createElement } from "react";
import { describe, it, expect } from "vitest";

import { PLUGIN_PERMISSION_SCOPES } from "@/lib/permissions/slots";
import { mockFetch, sentRequest } from "@/lib/testing/fetch";
import { IntlTestProvider, renderWithIntl } from "@/lib/testing/intl";
import en from "@/plugins/compose/src/i18n/en.json";
import { PERMISSION_SCOPE_PARENTS } from "@/plugins/compose/src/permissions";
import "@/plugins/compose/src/slots/scopes";

describe("Compose's permission scopes", () => {
  it("registers conversation under the parent the backend gives it", () => {
    expect(PLUGIN_PERMISSION_SCOPES.get("compose")).toMatchObject([
      { name: "conversation", parent: PERMISSION_SCOPE_PARENTS.conversation },
    ]);
  });

  it("describes conversation in the reader's language", () => {
    const [scope] = PLUGIN_PERMISSION_SCOPES.get("compose") ?? [];

    renderWithIntl(createElement(scope.description!), en);

    expect(screen.getByText("A chat conversation in Compose.")).toBeInTheDocument();
  });

  it("labels the conversation field in the reader's language", () => {
    const [scope] = PLUGIN_PERMISSION_SCOPES.get("compose") ?? [];

    const { result } = renderHook(scope.useObjectLabel, {
      wrapper: ({ children }) => createElement(IntlTestProvider, { messages: en, children }),
    });

    expect(result.current).toBe("Which conversation");
  });

  it("lists an owner's conversations by title, with an empty name for an untitled one", async () => {
    const spy = mockFetch({
      conversations: [
        { id: "abc", title: "Week 1 quiz" },
        { id: "def", title: null },
      ],
    });
    const [scope] = PLUGIN_PERMISSION_SCOPES.get("compose") ?? [];

    const objects = await scope.listObjects("test-token", "7");

    expect(new URL(sentRequest(spy).url).searchParams.get("owner_id")).toBe("7");
    expect(objects).toEqual([
      { id: "abc", name: "Week 1 quiz" },
      { id: "def", name: "" },
    ]);
  });
});
