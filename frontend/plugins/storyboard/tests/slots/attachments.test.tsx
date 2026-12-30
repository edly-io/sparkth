import { describe, it, expect } from "vitest";
import { ClipboardList } from "lucide-react";

import { ATTACHMENT_SOURCES } from "@/plugins/compose/lib";
import "@/plugins/storyboard/src/index";

describe("storyboard's attachment source", () => {
  // Importing the plugin's entry point, not the slot file, shows the entry point contributes it.
  it("offers Compose one source, creating from a storyboard", () => {
    const sources = ATTACHMENT_SOURCES.get("storyboard");

    expect(sources).toHaveLength(1);
    expect(sources![0].id).toBe("storyboard");
    expect(sources![0].label).toBe("Create from storyboard");
    expect(sources![0].icon).toBe(ClipboardList);
  });

  it("loads the attachment picker", async () => {
    const source = ATTACHMENT_SOURCES.get("storyboard")![0];

    const { default: Picker } = await source.loadPicker();

    expect(typeof Picker).toBe("function");
  });
});
