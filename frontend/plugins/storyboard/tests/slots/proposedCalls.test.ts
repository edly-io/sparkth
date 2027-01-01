import { describe, it, expect } from "vitest";

import { PROPOSED_CALL_VIEWS } from "@/plugins/compose/lib";
import CourseSummary from "@/plugins/storyboard/src/components/ui/CourseSummary";
import "@/plugins/storyboard/src/index";

describe("storyboard's proposed-call view", () => {
  // Importing the plugin's entry point, not the slot file, shows the entry point contributes it.
  it("offers Compose one view, for the tool that creates a course", () => {
    const views = PROPOSED_CALL_VIEWS.get("storyboard");

    expect(views).toHaveLength(1);
    expect(views![0].toolName).toBe("storyboard_create_course");
  });

  it("leaves the Confirm and Cancel options to Compose", () => {
    const view = PROPOSED_CALL_VIEWS.get("storyboard")![0];

    expect(view.answersForItself).toBeFalsy();
  });

  it("storyboard_create_course loads the course summary", async () => {
    const view = PROPOSED_CALL_VIEWS.get("storyboard")![0];

    const { default: Loaded } = await view.load();

    expect(Loaded).toBe(CourseSummary);
  });
});
