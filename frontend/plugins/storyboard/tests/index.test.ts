import { describe, it, expect } from "vitest";

import { PLUGINS } from "@/lib/plugins/slots";
import { ATTACHMENT_SOURCES } from "@/plugins/compose/lib";
import en from "@/plugins/storyboard/src/i18n/en.json";
import fr from "@/plugins/storyboard/src/i18n/fr.json";
import "@/plugins/storyboard/src/index";

describe("storyboard plugin", () => {
  it("sets its definition in the plugins slot, without a page", () => {
    const definition = PLUGINS.get("storyboard");

    expect(definition?.name).toBe("storyboard");
    expect(definition?.loadComponent).toBeUndefined();
  });

  it("contributes its attachment source to Compose", () => {
    expect(ATTACHMENT_SOURCES.get("storyboard")).toHaveLength(1);
  });

  it("loads the catalog of the requested locale", async () => {
    const definition = PLUGINS.get("storyboard");

    expect(await definition?.loadMessages?.("en")).toEqual(en);
    expect(await definition?.loadMessages?.("fr")).toEqual(fr);
  });
});
