import { PROPOSED_CALL_VIEWS } from "@/plugins/compose/lib";
import { STORYBOARD_PLUGIN_NAME } from "@/plugins/storyboard/src/constants";

PROPOSED_CALL_VIEWS.set(STORYBOARD_PLUGIN_NAME, [
  {
    toolName: "storyboard_create_course",
    load: () => import("@/plugins/storyboard/src/components/ui/CourseSummary"),
  },
]);
