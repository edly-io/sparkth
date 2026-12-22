import { useTranslations } from "next-intl";

import { PLUGIN_PERMISSION_SCOPES } from "@/lib/permissions/slots";
import type { ScopeObject } from "@/lib/permissions/types";
import { listConversations } from "@/plugins/compose/src/client";
import { COMPOSE_PLUGIN_NAME } from "@/plugins/compose/src/constants";
import { PERMISSION_SCOPE_PARENTS } from "@/plugins/compose/src/permissions";

async function listConversationObjects(token: string, ownerId: string): Promise<ScopeObject[]> {
  const conversations = await listConversations(token, { ownerId: Number(ownerId) });
  return conversations.map(({ id, title }) => ({ id, name: title ?? "" }));
}

function ConversationDescription(): string {
  const t = useTranslations("compose");
  return t("scopes.conversation.description");
}

function useConversationLabel(): string {
  const t = useTranslations("compose");
  return t("scopes.conversation.which");
}

PLUGIN_PERMISSION_SCOPES.set(COMPOSE_PLUGIN_NAME, [
  {
    name: "conversation",
    parent: PERMISSION_SCOPE_PARENTS.conversation,
    description: ConversationDescription,
    useObjectLabel: useConversationLabel,
    listObjects: listConversationObjects,
  },
]);
