import type { PermissionsTab } from "@/core/permissions/components/ui/PermissionsNav";
import { GROUPS_PATH, PEOPLE_AND_ACCESS_PATH, ROLES_PATH } from "@/core/permissions/paths";

/** The Access & permissions tabs, in the order the tab bar shows them. */
export const PERMISSIONS_TABS = [
  { key: "people", href: PEOPLE_AND_ACCESS_PATH },
  { key: "roles", href: ROLES_PATH },
  { key: "groups", href: GROUPS_PATH },
] as const satisfies readonly PermissionsTab[];
