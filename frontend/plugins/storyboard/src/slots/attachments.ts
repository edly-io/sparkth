import { ClipboardList } from "lucide-react";

import { ATTACHMENT_SOURCES } from "@/plugins/compose/lib";
import { STORYBOARD_PLUGIN_NAME } from "@/plugins/storyboard/src/constants";

ATTACHMENT_SOURCES.set(STORYBOARD_PLUGIN_NAME, [
  {
    id: STORYBOARD_PLUGIN_NAME,
    label: "Create from storyboard",
    icon: ClipboardList,
    loadPicker: () => import("@/plugins/storyboard/src/components/ui/AttachmentPicker"),
  },
]);
